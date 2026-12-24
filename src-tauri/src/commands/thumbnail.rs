use crate::models::{ThumbnailRequest, ThumbnailResult};
use crate::utils::engine::{ffmpeg_path, project_dir};
use crate::utils::process::apply_no_window;
use std::{
    path::{Path, PathBuf},
    process::Command,
    sync::Arc,
    thread,
};

#[tauri::command]
pub async fn generate_thumbnails(
    app: tauri::AppHandle,
    request: ThumbnailRequest,
) -> Result<Vec<ThumbnailResult>, String> {
    tauri::async_runtime::spawn_blocking(move || generate_thumbnails_blocking(app, request))
        .await
        .map_err(|error| error.to_string())?
}

fn generate_thumbnails_blocking(
    app: tauri::AppHandle,
    request: ThumbnailRequest,
) -> Result<Vec<ThumbnailResult>, String> {
    let project_dir = project_dir(&app)?;
    let ffmpeg = Arc::new(ffmpeg_path(&project_dir, "ffmpeg"));
    let handles: Vec<_> = request
        .videos
        .into_iter()
        .map(|video| {
            let ffmpeg = Arc::clone(&ffmpeg);
            thread::spawn(move || {
                let video_path = PathBuf::from(&video);
                if !video_path.is_file() {
                    return ThumbnailResult {
                        video,
                        thumbnail: String::new(),
                        error: "视频文件不存在".to_string(),
                    };
                }

                match run_thumbnail_command(&ffmpeg, &video_path) {
                    Ok(thumbnail) => ThumbnailResult {
                        video,
                        thumbnail,
                        error: String::new(),
                    },
                    Err(error) => ThumbnailResult {
                        video,
                        thumbnail: String::new(),
                        error,
                    },
                }
            })
        })
        .collect();

    handles
        .into_iter()
        .map(|h| h.join().map_err(|_| "缩略图线程崩溃".to_string()))
        .collect()
}

fn run_thumbnail_command(ffmpeg: &Path, video: &Path) -> Result<String, String> {
    let mut command = Command::new(ffmpeg);
    command
        .arg("-hide_banner")
        .arg("-loglevel")
        .arg("error")
        .arg("-y")
        .arg("-ss")
        .arg("1")
        .arg("-i")
        .arg(video)
        .arg("-frames:v")
        .arg("1")
        .arg("-vf")
        .arg("scale=192:-1")
        .arg("-q:v")
        .arg("3")
        .args(["-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]);
    apply_no_window(&mut command);

    let output = command
        .output()
        .map_err(|error| format!("无法生成预览图：{error}"))?;
    if output.status.success() && !output.stdout.is_empty() {
        return Ok(format!(
            "data:image/jpeg;base64,{}",
            base64_encode(&output.stdout)
        ));
    }

    let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
    Err(if stderr.is_empty() {
        "无法生成预览图".to_string()
    } else {
        stderr
    })
}

fn base64_encode(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut output = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b0 = chunk[0];
        let b1 = *chunk.get(1).unwrap_or(&0);
        let b2 = *chunk.get(2).unwrap_or(&0);

        output.push(TABLE[(b0 >> 2) as usize] as char);
        output.push(TABLE[(((b0 & 0b0000_0011) << 4) | (b1 >> 4)) as usize] as char);
        if chunk.len() > 1 {
            output.push(TABLE[(((b1 & 0b0000_1111) << 2) | (b2 >> 6)) as usize] as char);
        } else {
            output.push('=');
        }
        if chunk.len() > 2 {
            output.push(TABLE[(b2 & 0b0011_1111) as usize] as char);
        } else {
            output.push('=');
        }
    }
    output
}
