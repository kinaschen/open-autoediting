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

pub fn run() {
    tauri::Builder::default()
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
