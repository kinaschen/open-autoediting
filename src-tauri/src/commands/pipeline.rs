use crate::models::{FissionRequest, FissionResult, PipelineRequest, PipelineResult};
use crate::state::PipelineProcessState;
use crate::utils::engine::{bundled_engine, engine_dir, ffmpeg_path, has_command, project_dir};
use crate::utils::parser::StdoutMetricsParser;
use crate::utils::process::{emit_pipeline_log, run_command_streaming, terminate_process_tree};
use std::{env, fs, path::Path, process::Command, sync::atomic::Ordering};

#[tauri::command]
pub async fn run_pipeline(
    app: tauri::AppHandle,
    state: tauri::State<'_, PipelineProcessState>,
    request: PipelineRequest,
) -> Result<PipelineResult, String> {
    state
        .run_exclusive(move |process| run_pipeline_blocking(app, request, process))
        .await
}

#[tauri::command]
pub fn cancel_pipeline(state: tauri::State<'_, PipelineProcessState>) -> Result<(), String> {
    state.request_cancel(terminate_process_tree)
}

#[tauri::command]
pub async fn run_fission(
    app: tauri::AppHandle,
    state: tauri::State<'_, PipelineProcessState>,
    request: FissionRequest,
) -> Result<FissionResult, String> {
    state
        .run_exclusive(move |process| run_fission_blocking(app, request, process))
        .await
}

fn engine_command(app: &tauri::AppHandle, project_dir: &Path) -> Command {
    let engine_dir = engine_dir(project_dir);
    let mut command = if let Some(engine) = bundled_engine(project_dir) {
        emit_pipeline_log(app, format!("✓ 已就绪侧边处理引擎：{}", engine.display()));
        let mut cmd = Command::new(engine);
        cmd.current_dir(&engine_dir);
        cmd
    } else if has_command(&env::var("UV_BIN").unwrap_or_else(|_| "uv".to_string())) {
        emit_pipeline_log(app, "✓ 已找到 uv 环境，准备启动引擎");
        let uv = env::var("UV_BIN").unwrap_or_else(|_| "uv".to_string());
        let mut cmd = Command::new(&uv);
        cmd.current_dir(&engine_dir)
            .arg("--cache-dir")
            .arg(engine_dir.join(".uv-cache"))
            .arg("run")
            .arg("python")
            .arg(engine_dir.join("run_pipeline.py"));
        cmd
    } else {
        emit_pipeline_log(app, "✓ 准备通过本地 python3 环境启动引擎");
        let python = env::var("PYTHON_BIN").unwrap_or_else(|_| "python3".to_string());
        let mut cmd = Command::new(&python);
        cmd.current_dir(&engine_dir)
            .arg(engine_dir.join("run_pipeline.py"));
        cmd
    };

    command
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONUNBUFFERED", "1")
        .env("FFMPEG_BIN", ffmpeg_path(project_dir, "ffmpeg"))
        .env("FFPROBE_BIN", ffmpeg_path(project_dir, "ffprobe"));
    command
}

fn run_fission_blocking(
    app: tauri::AppHandle,
    request: FissionRequest,
    process_state: PipelineProcessState,
) -> Result<FissionResult, String> {
    validate_fission_request(&request)?;
    let project_dir = project_dir(&app)?;
    let mut command = engine_command(&app, &project_dir);
    add_export_args(&mut command, &request.export);
    command
        .args(["--fission", "--opening-dir"])
        .arg(&request.opening_dir)
        .args(["--middle-dir"])
        .arg(&request.middle_dir)
        .args(["--ending-dir"])
        .arg(&request.ending_dir)
        .args(["--fission-output-dir"])
        .arg(&request.output_dir)
        .args(["--target-width"])
        .arg(request.target_width.to_string())
        .args(["--aspect-ratio"])
        .arg(&request.aspect_ratio)
        .args(["--encoder"])
        .arg(&request.encoder)
        .args(["--quality"])
        .arg(&request.quality);
    command
        .args(["--middle-count"])
        .arg(request.middle_count.to_string())
        .args(["--max-videos"])
        .arg(request.max_videos.to_string());
    emit_pipeline_log(&app, "裂变引擎已启动，等待处理日志");
    let mut parser = StdoutMetricsParser::new();
    let output = run_command_streaming(
        app,
        command,
        process_state.clone(),
        &mut parser,
        &request.output_dir,
    )?;
    let cancelled = process_state.cancel_requested.load(Ordering::SeqCst);
    Ok(parser.into_fission_result(output.exit_code, output.stdout, output.stderr, cancelled))
}

fn validate_fission_request(request: &FissionRequest) -> Result<(), String> {
    for (label, value) in [
        ("开头片段目录", &request.opening_dir),
        ("中间片段目录", &request.middle_dir),
        ("结尾片段目录", &request.ending_dir),
        ("输出目录", &request.output_dir),
    ] {
        let path = Path::new(value);
        if label == "输出目录" {
            if path.exists() && !path.is_dir() {
                return Err(format!("{label}不是文件夹：{value}"));
            }
            fs::create_dir_all(path).map_err(|error| format!("无法创建输出目录：{error}"))?;
        } else if !path.is_dir() {
            return Err(format!("{label}不存在或不是文件夹：{value}"));
        }
    }
    if !matches!(request.target_width, 720 | 1080) {
        return Err("输出宽度只能是 720 或 1080。".to_string());
    }
    if !matches!(request.aspect_ratio.as_str(), "9:16" | "16:9") {
        return Err("宽高比只能是 9:16 或 16:9。".to_string());
    }
    if !matches!(
        request.encoder.as_str(),
        "auto" | "libx264" | "h264_videotoolbox" | "h264_nvenc" | "h264_qsv" | "h264_amf"
    ) {
        return Err(format!("不支持的编码器：{}", request.encoder));
    }
    if !matches!(request.quality.as_str(), "fast" | "balanced" | "quality") {
        return Err(format!("不支持的质量档：{}", request.quality));
    }
    if request.middle_count == 0 {
        return Err("中间片段数必须大于 0。".to_string());
    }
    if request.max_videos == 0 {
        return Err("最多生成视频数必须大于 0。".to_string());
    }
    Ok(())
}

fn run_pipeline_blocking(
    app: tauri::AppHandle,
    request: PipelineRequest,
    process_state: PipelineProcessState,
) -> Result<PipelineResult, String> {
    emit_pipeline_log(&app, "正在检查输入视频与输出路径...");
    if let Err(e) = validate_request(&request) {
        emit_pipeline_log(&app, format!("❌ 基础校验失败：{e}"));
        return Err(e);
    }
    emit_pipeline_log(&app, "✓ 输入视频与输出路径校验通过");

    emit_pipeline_log(&app, "正在准备本地处理引擎与脚本...");
    let project_dir = match project_dir(&app) {
        Ok(dir) => dir,
        Err(e) => {
            emit_pipeline_log(&app, format!("❌ 定位引擎目录失败：{e}"));
            return Err(e);
        }
    };
    let engine_dir = engine_dir(&project_dir);

    let mut command = engine_command(&app, &project_dir);
    add_export_args(&mut command, &request.export);
    command
        .arg("--config")
        .arg(engine_dir.join("config.yaml"))
        .arg("--input");
    for video in &request.input_videos {
        command.arg(video);
    }
    command
        .arg("--output-root")
        .arg(&request.output_root)
        .arg("--threshold")
        .arg(request.threshold.to_string())
        .arg("--min-scene-len")
        .arg(request.min_scene_len.to_string())
        .arg("--merge-shorter-than")
        .arg(request.merge_shorter_than.to_string())
        .arg("--boundary-dedupe-frames")
        .arg(request.boundary_dedupe_frames.to_string())
        .arg(if request.strategy1_enabled {
            "--strategy1-enabled"
        } else {
            "--no-strategy1-enabled"
        })
        .arg(if request.strategy2_enabled {
            "--strategy2-enabled"
        } else {
            "--no-strategy2-enabled"
        })
        .arg("--strategy1-count")
        .arg(request.strategy1_count.to_string())
        .arg("--strategy2-count")
        .arg(request.strategy2_count.to_string())
        .arg("--middle-count")
        .arg(request.middle_count.to_string())
        .arg("--body-count")
        .arg(request.body_count.to_string())
        .arg("--min-duration")
        .arg(request.min_duration.to_string())
        .arg("--max-duration")
        .arg(request.max_duration.to_string())
        .arg("--min-clip-duration")
        .arg(request.min_clip_duration.to_string())
        .arg("--min-sources")
        .arg(request.min_sources.to_string())
        .arg("--max-source-ratio")
        .arg(request.max_source_ratio.to_string())
        .arg("--encoder")
        .arg(&request.encoder)
        .arg("--quality")
        .arg(&request.quality)
        .arg("--seed")
        .arg(request.seed.to_string());

    if request.smart_mix && !request.split_only {
        command
            .arg("--auto-mix-count")
            .arg(request.mix_count.to_string());
    }
    if request.smart_split {
        command.arg("--smart-split");
    }
    if request.split_only {
        command.arg("--split-only");
    }

    emit_pipeline_log(&app, "视频处理引擎已启动，等待处理日志");
    let mut parser = StdoutMetricsParser::new();
    let output = run_command_streaming(
        app.clone(),
        command,
        process_state.clone(),
        &mut parser,
        &request.output_root,
    )?;
    let cancelled = process_state.cancel_requested.load(Ordering::SeqCst);

    Ok(parser.into_pipeline_result(output.exit_code, output.stdout, output.stderr, cancelled))
}

fn validate_request(request: &PipelineRequest) -> Result<(), String> {
    if request.input_videos.is_empty() {
        return Err("请至少选择一个输入视频。".to_string());
    }
    for video in &request.input_videos {
        let path = Path::new(video);
        if !path.is_file() {
            return Err(format!("视频文件不存在：{video}"));
        }
        let is_mp4 = path
            .extension()
            .and_then(|ext| ext.to_str())
            .map(|ext| ext.eq_ignore_ascii_case("mp4"))
            .unwrap_or(false);
        if !is_mp4 {
            return Err(format!("仅支持 MP4 格式：{video}"));
        }
    }

    let output_root = Path::new(&request.output_root);
    if !output_root.exists() {
        fs::create_dir_all(output_root).map_err(|e| format!("无法创建输出目录：{e}"))?;
    } else if !output_root.is_dir() {
        return Err(format!(
            "输出路径不是文件夹：{}",
            output_root.to_string_lossy()
        ));
    }

    for (name, value) in [
        ("切片阈值", request.threshold),
        ("最短镜头", request.min_scene_len),
        ("短片段合并阈值", request.merge_shorter_than),
        ("最短成片时长", request.min_duration),
        ("最长成片时长", request.max_duration),
        ("最短素材时长", request.min_clip_duration),
        ("单来源占比上限", request.max_source_ratio),
    ] {
        if !value.is_finite() {
            return Err(format!("{name}必须是有限数字。"));
        }
    }

    if request.threshold <= 0.0 {
        return Err("切片阈值必须大于 0。".to_string());
    }
    if request.min_scene_len <= 0.0 {
        return Err("最短镜头必须大于 0 秒。".to_string());
    }
    if request.merge_shorter_than < 0.0 {
        return Err("短片段合并阈值不能为负数。".to_string());
    }
    if !matches!(
        request.encoder.as_str(),
        "auto" | "libx264" | "h264_videotoolbox" | "h264_nvenc" | "h264_qsv" | "h264_amf"
    ) {
        return Err(format!("不支持的编码器：{}", request.encoder));
    }
    if !matches!(request.quality.as_str(), "fast" | "balanced" | "quality") {
        return Err(format!("不支持的质量档：{}", request.quality));
    }

    if !request.split_only {
        if request.smart_mix {
            if request.mix_count == 0 {
                return Err("生成条数必须大于 0。".to_string());
            }
        } else {
            if !request.strategy1_enabled && !request.strategy2_enabled {
                return Err("请至少选择一种混剪策略。".to_string());
            }
            if request.strategy1_enabled && request.strategy1_count == 0 {
                return Err("策略一生成条数必须大于 0。".to_string());
            }
            if request.strategy2_enabled && request.strategy2_count == 0 {
                return Err("策略二生成条数必须大于 0。".to_string());
            }
            if request.strategy1_enabled && request.middle_count == 0 {
                return Err("策略一中间片段数必须大于 0。".to_string());
            }
            if request.strategy2_enabled && request.body_count == 0 {
                return Err("策略二主体片段数必须大于 0。".to_string());
            }
        }
        if request.min_duration <= 0.0 || request.max_duration <= 0.0 {
            return Err("成片时长必须大于 0 秒。".to_string());
        }
        if request.min_duration > request.max_duration {
            return Err("最短成片时长不能大于最长成片时长。".to_string());
        }
        if request.min_clip_duration < 0.0 {
            return Err("素材最短时长不能为负数。".to_string());
        }
        if request.min_sources == 0 {
            return Err("最少来源数必须大于 0。".to_string());
        }
        if request.min_sources as usize > request.input_videos.len() {
            return Err(format!(
                "最少来源数为 {}，但只选择了 {} 个视频。",
                request.min_sources,
                request.input_videos.len()
            ));
        }
        if !(0.0 < request.max_source_ratio && request.max_source_ratio <= 1.0) {
            return Err("单来源占比上限必须大于 0 且不超过 1。".to_string());
        }
    }

    Ok(())
}

fn add_export_args(cmd: &mut Command, options: &crate::models::ExportOptions) {
    if !options.file_prefix.trim().is_empty() {
        cmd.arg(format!("--file-prefix={}", options.file_prefix.trim()));
    }
    if options.developer_mode {
        cmd.arg("--developer-mode");
    }
}

#[tauri::command]
pub async fn probe_encoder(app: tauri::AppHandle) -> Result<Vec<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_dir(&app)?;
        let mut cmd = engine_command(&app, &root);
        crate::utils::process::apply_no_window(&mut cmd);
        let result = cmd
            .arg("--probe-encoders")
            .output()
            .map_err(|e| e.to_string())?;
        if !result.status.success() {
            return Err("试编码未完成".to_owned());
        }
        serde_json::from_slice(&result.stdout).map_err(|_| "试编码结果无效".to_owned())
    })
    .await
    .map_err(|e| e.to_string())?
}
