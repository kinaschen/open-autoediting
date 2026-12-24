use std::{
    fs,
    path::{Path, PathBuf},
};

#[cfg(target_os = "macos")]
use std::process::Command;

#[tauri::command]
pub fn open_dir(path: String) -> Result<(), String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("没有可打开的输出路径。".to_string());
    }

    let raw_path = PathBuf::from(trimmed);
    let target = if raw_path.is_file() {
        raw_path
            .parent()
            .map(Path::to_path_buf)
            .ok_or_else(|| "无法定位文件所在目录。".to_string())?
    } else {
        raw_path
    };
    if !target.is_dir() {
        return Err(format!("输出文件夹不存在：{}", target.to_string_lossy()));
    }
    let target = fs::canonicalize(&target).unwrap_or(target);

    #[cfg(target_os = "macos")]
    {
        let output = Command::new("/usr/bin/open")
            .arg(&target)
            .output()
            .map_err(|error| format!("无法调用 Finder 打开文件夹：{error}"))?;
        if output.status.success() {
            return Ok(());
        }
    }

    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    let opener_error = match tauri_plugin_opener::open_path(&target, None::<&str>) {
        Ok(()) => return Ok(()),
        Err(error) => error.to_string(),
    };

    #[cfg(target_os = "windows")]
    {
        open_windows_folder(&target)?;
    }

    Ok(())
}

#[cfg(target_os = "windows")]
fn windows_explorer_path(path: &Path) -> String {
    let mut value = path.to_string_lossy().replace('/', "\\");
    if let Some(stripped) = value.strip_prefix(r"\\?\UNC\") {
        value = format!(r"\\{}", stripped);
    } else if let Some(stripped) = value.strip_prefix(r"\\?\") {
        value = stripped.to_string();
    }
    value
}

#[cfg(target_os = "windows")]
fn wide_null(value: &str) -> Vec<u16> {
    value.encode_utf16().chain(std::iter::once(0)).collect()
}

#[cfg(target_os = "windows")]
fn open_windows_folder(path: &Path) -> Result<(), String> {
    use windows_sys::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};

    let folder = windows_explorer_path(path);
    let operation = wide_null("open");
    let folder_wide = wide_null(&folder);
    let result = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            operation.as_ptr(),
            folder_wide.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            SW_SHOWNORMAL,
        )
    } as isize;

    if result <= 32 {
        return Err(format!(
            "Windows 打开文件夹失败，ShellExecuteW 返回码：{result}，路径：{folder}"
        ));
    }
    Ok(())
}
