use serde::Serialize;
use std::{collections::HashSet, fs, path::PathBuf};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct VideoImportResult {
    videos: Vec<String>,
    warnings: Vec<String>,
}

#[tauri::command]
pub async fn collect_input_videos(paths: Vec<String>) -> Result<VideoImportResult, String> {
    tauri::async_runtime::spawn_blocking(move || collect_videos(paths))
        .await
        .map_err(|error| error.to_string())
}

fn collect_videos(paths: Vec<String>) -> VideoImportResult {
    let mut pending: Vec<PathBuf> = paths.into_iter().map(PathBuf::from).collect();
    let mut seen = HashSet::new();
    let mut videos = Vec::new();
    let mut warnings = Vec::new();
    while let Some(path) = pending.pop() {
        let path = match fs::canonicalize(&path) {
            Ok(path) => path,
            Err(_) => {
                warnings.push(format!("无法读取：{}", path.display()));
                continue;
            }
        };
        if !seen.insert(path.clone()) {
            continue;
        }
        if path.is_dir() {
            let entries = match fs::read_dir(&path) {
                Ok(entries) => entries,
                Err(_) => {
                    warnings.push(format!("无法读取文件夹：{}", path.display()));
                    continue;
                }
            };
            for entry in entries {
                let entry = match entry {
                    Ok(entry) => entry,
                    Err(_) => {
                        warnings.push(format!("文件夹中有无法读取的项目：{}", path.display()));
                        continue;
                    }
                };
                if entry.file_name().to_string_lossy().starts_with('.') {
                    continue;
                }
                match entry.file_type() {
                    // Do not follow nested symlinks into cycles or other trees.
                    Ok(kind) if kind.is_file() || kind.is_dir() => pending.push(entry.path()),
                    Err(_) => warnings.push(format!("无法读取：{}", entry.path().display())),
                    _ => {}
                }
            }
        } else if path.is_file() {
            let extension = path
                .extension()
                .and_then(|value| value.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if extension == "mp4" {
                videos.push(path.to_string_lossy().into_owned());
            }
        }
    }
    videos.sort();
    VideoImportResult { videos, warnings }
}
