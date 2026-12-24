use crate::utils::process::{apply_no_window, emit_pipeline_log};
use std::{
    env,
    fs::{self, File},
    io::{self, Read},
    path::{Path, PathBuf},
    process::Command,
};
use tauri::Manager;
use zip::ZipArchive;

pub fn bundled_engine(project_dir: &Path) -> Option<PathBuf> {
    let target = platform_target();
    let name = if cfg!(target_os = "windows") {
        "video-engine.exe"
    } else {
        "video-engine"
    };

    let possible_paths = [
        project_dir
            .join("bin")
            .join(target)
            .join("video-engine")
            .join(name),
        project_dir
            .join("bin")
            .join(target)
            .join("video-engine")
            .join("video-engine")
            .join(name),
        project_dir.join("bin").join("video-engine").join(name),
        project_dir.join("bin").join(name),
    ];

    let path = possible_paths.into_iter().find(|path| path.is_file())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o755));
    }
    Some(path)
}

pub fn platform_target() -> &'static str {
    if cfg!(all(target_os = "macos", target_arch = "aarch64")) {
        "aarch64-apple-darwin"
    } else if cfg!(all(target_os = "windows", target_arch = "x86_64")) {
        "x86_64-pc-windows-msvc"
    } else {
        "unknown"
    }
}

pub fn ffmpeg_path(project_dir: &Path, name: &str) -> PathBuf {
    let executable_name = if cfg!(target_os = "windows") {
        format!("{name}.exe")
    } else {
        name.to_string()
    };
    project_dir
        .join("tools")
        .join("ffmpeg")
        .join("bin")
        .join(executable_name)
}

pub fn engine_dir(project_dir: &Path) -> PathBuf {
    let nested_engine = project_dir.join("engine");
    if nested_engine.join("run_pipeline.py").exists() {
        nested_engine
    } else {
        project_dir.to_path_buf()
    }
}

pub fn project_dir(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    if cfg!(debug_assertions) {
        let current = env::current_dir().map_err(|error| error.to_string())?;
        if current.join("engine").join("run_pipeline.py").exists() {
            return Ok(current);
        }
        if current.join("run_pipeline.py").exists()
            && current.file_name().and_then(|name| name.to_str()) == Some("engine")
        {
            if let Some(parent) = current.parent() {
                return Ok(parent.to_path_buf());
            }
        }
        if let Some(parent) = current.parent() {
            if parent.join("engine").join("run_pipeline.py").exists() {
                return Ok(parent.to_path_buf());
            }
        }
        return Ok(current);
    }

    let resource_dir = app
        .path()
        .resource_dir()
        .map_err(|error| format!("找不到应用内置资源目录：{error}"))?;
    let engine_dir = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("找不到应用数据目录：{error}"))?
        .join("engine");

    let resource_base = if resource_dir.join("engine").join("run_pipeline.py").exists() {
        resource_dir
    } else {
        resource_dir.join("_up_")
    };

    prepare_engine_workspace(app, &resource_base, &engine_dir)
        .map_err(|error| format!("无法准备视频处理引擎目录：{error}"))?;
    Ok(engine_dir)
}

pub fn prepare_engine_workspace(
    app: &tauri::AppHandle,
    resource_base: &Path,
    engine_dir: &Path,
) -> io::Result<()> {
    fs::create_dir_all(engine_dir)?;
    emit_pipeline_log(app, "正在同步处理脚本");
    let script_dir = resource_base.join("engine");
    for file_name in [
        "config.yaml",
        "pyproject.toml",
        "uv.lock",
        "run_pipeline.py",
        "shot_split_pyscenedetect.py",
        "mix_shots.py",
        "make_preview.py",
        "video_tools.py",
        "delivery.py",
        "pipeline_config.py",
        "fission.py",
    ] {
        copy_if_changed(&script_dir.join(file_name), &engine_dir.join(file_name))?;
    }

    let bundled_tools = resource_base.join("tools");
    if bundled_tools.exists() {
        emit_pipeline_log(app, "正在准备 ffmpeg 工具");
        copy_dir_if_changed(&bundled_tools, &engine_dir.join("tools"))?;
    }

    let bundled_engine = resource_base
        .join("sidecars")
        .join(platform_target())
        .join("video-engine.zip");
    if bundled_engine.exists() {
        emit_pipeline_log(app, "正在准备视频处理引擎，首次运行可能需要稍等");
        let engine_destination = engine_dir
            .join("bin")
            .join(platform_target())
            .join("video-engine");
        unzip_if_needed(&bundled_engine, &engine_destination)?;
    }

    Ok(())
}

pub fn unzip_if_needed(source_zip: &Path, destination: &Path) -> io::Result<()> {
    let marker = destination.join(".extracted-fingerprint");
    let zip_fingerprint = file_fingerprint(source_zip)?;
    let marker_value = fs::read_to_string(&marker).unwrap_or_default();
    if marker_value == zip_fingerprint && destination.exists() {
        return Ok(());
    }

    if destination.exists() {
        fs::remove_dir_all(destination)?;
    }
    fs::create_dir_all(destination.parent().unwrap_or(destination))?;

    let file = File::open(source_zip)?;
    let mut archive = ZipArchive::new(file).map_err(io::Error::other)?;
    for index in 0..archive.len() {
        let mut entry = archive.by_index(index).map_err(io::Error::other)?;
        let Some(enclosed) = entry.enclosed_name() else {
            continue;
        };
        let mut components = enclosed.components();
        let first = components.next();
        if first.is_none() {
            continue;
        }
        let relative = components.as_path();
        if relative.as_os_str().is_empty() {
            continue;
        }

        let output_path = destination.join(relative);
        if entry.is_dir() {
            fs::create_dir_all(&output_path)?;
            continue;
        }
        if let Some(parent) = output_path.parent() {
            fs::create_dir_all(parent)?;
        }
        let output_file = File::create(&output_path)?;
        let mut output = io::BufWriter::with_capacity(256 * 1024, output_file);
        io::copy(&mut entry, &mut output)?;

        #[cfg(unix)]
        if let Some(mode) = entry.unix_mode() {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&output_path, fs::Permissions::from_mode(mode))?;
        }
    }
    fs::write(marker, zip_fingerprint)?;
    Ok(())
}

pub fn file_fingerprint(path: &Path) -> io::Result<String> {
    let meta = fs::metadata(path)?;
    let mut file = File::open(path)?;
    let mut hash = 0xcbf29ce484222325u64;

    // 用文件大小和头尾 64KB 做极速摘要计算，避免耗时数秒的大文件全量字节遍历
    hash ^= meta.len();
    let mut buffer = [0u8; 64 * 1024];
    let head_read = file.read(&mut buffer)?;
    for byte in &buffer[..head_read] {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }

    if meta.len() > 64 * 1024 {
        use std::io::Seek;
        let _ = file.seek(io::SeekFrom::End(-(64 * 1024)));
        let tail_read = file.read(&mut buffer)?;
        for byte in &buffer[..tail_read] {
            hash ^= u64::from(*byte);
            hash = hash.wrapping_mul(0x100000001b3);
        }
    }

    Ok(format!("{hash:016x}"))
}

pub fn copy_dir_if_changed(source: &Path, destination: &Path) -> io::Result<()> {
    fs::create_dir_all(destination)?;
    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let source_path = entry.path();
        let destination_path = destination.join(entry.file_name());
        if source_path.is_dir() {
            copy_dir_if_changed(&source_path, &destination_path)?;
        } else {
            copy_if_changed(&source_path, &destination_path)?;
        }
    }
    Ok(())
}

pub fn copy_if_changed(source: &Path, destination: &Path) -> io::Result<()> {
    let should_copy = match (fs::metadata(source), fs::metadata(destination)) {
        (Ok(source_meta), Ok(destination_meta)) => {
            source_meta.len() != destination_meta.len()
                || (source_meta.len() <= 1_048_576 && fs::read(source)? != fs::read(destination)?)
        }
        (Ok(_), Err(_)) => true,
        (Err(error), _) => return Err(error),
    };

    if should_copy {
        if let Some(parent) = destination.parent() {
            fs::create_dir_all(parent)?;
        }
        fs::copy(source, destination)?;
    }
    Ok(())
}

pub fn has_command(command: &str) -> bool {
    let mut command = Command::new(command);
    command.arg("--version");
    apply_no_window(&mut command);
    command
        .output()
        .map(|output| output.status.success())
        .unwrap_or(false)
}
