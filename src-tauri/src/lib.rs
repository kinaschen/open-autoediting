pub mod commands;
pub mod models;
pub mod state;
pub mod utils;

pub use commands::import::*;
pub use commands::opener::*;
pub use commands::pipeline::*;
pub use commands::system::*;
pub use commands::thumbnail::*;
pub use state::PipelineProcessState;

#[cfg(any(windows, test))]
fn startup_height(work_height: u32, frame: u32, scale: f64) -> u32 {
    let available = work_height.saturating_sub(frame);
    let target = (work_height as f64 * 0.9).round() as u32;
    target
        .saturating_sub(frame)
        .clamp(
            (600.0 * scale).round() as u32,
            (1000.0 * scale).round() as u32,
        )
        .min(available)
}

#[cfg(windows)]
fn fit_window(window: &tauri::WebviewWindow) -> tauri::Result<()> {
    if let Some(monitor) = window.current_monitor()? {
        let mut size = window.inner_size()?;
        let frame = window.outer_size()?.height.saturating_sub(size.height);
        size.height = startup_height(
            monitor.work_area().size.height,
            frame,
            monitor.scale_factor(),
        );
        window.set_size(size)?;
        window.center()?;
    }
    Ok(())
}

pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            use tauri::Manager;
            if let Some(window) = app.get_webview_window("main") {
                #[cfg(windows)]
                if let Err(error) = fit_window(&window) {
                    eprintln!("Could not adjust window size: {error}");
                }
                window.show()?;
            }
            Ok(())
        })
        .manage(PipelineProcessState::default())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            run_pipeline,
            run_fission,
            collect_input_videos,
            cancel_pipeline,
            open_dir,
            generate_thumbnails,
            system_overview,
            probe_encoder,
            get_disk_free_space
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    #[test]
    fn startup_height_accounts_for_frame_and_dpi() {
        assert_eq!(super::startup_height(1032, 40, 1.0), 889);
        assert_eq!(super::startup_height(1008, 60, 1.5), 900);
        assert_eq!(super::startup_height(2100, 60, 1.5), 1500);
    }

    use crate::utils::engine::file_fingerprint;
    #[cfg(unix)]
    use crate::utils::process::terminate_process_tree;
    use std::{fs, time::SystemTime};

    #[test]
    fn fingerprint_changes_when_same_size_content_changes() {
        let unique = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .expect("system clock")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "open-autoediting-fingerprint-{}-{unique}.zip",
            std::process::id()
        ));

        fs::write(&path, b"first").expect("write first content");
        let first = file_fingerprint(&path).expect("fingerprint first content");
        fs::write(&path, b"other").expect("write same-size content");
        let second = file_fingerprint(&path).expect("fingerprint second content");
        let _ = fs::remove_file(path);

        assert_ne!(first, second);
    }

    #[cfg(unix)]
    #[test]
    fn terminate_process_tree_stops_its_process_group() {
        use std::os::unix::process::CommandExt;
        use std::process::Command;

        let mut command = Command::new("/bin/sh");
        command.args(["-c", "sleep 30"]).process_group(0);
        let mut child = command.spawn().expect("spawn cancellable process");
        terminate_process_tree(child.id()).expect("terminate process group");
        let status = child.wait().expect("wait for cancelled process");

        assert!(!status.success());
    }
}
