use crate::models::{CommandRunResult, PipelineLogEvent};
use crate::state::PipelineProcessState;
use crate::utils::parser::StdoutMetricsParser;
use std::{
    io::{BufRead, BufReader, Read},
    process::{Command, Stdio},
    thread,
};
use tauri::{Emitter, Manager};

pub fn apply_no_window(_command: &mut Command) {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        _command.creation_flags(0x08000000);
    }
}

pub fn emit_pipeline_log(app: &tauri::AppHandle, line: impl Into<String>) {
    let _ = app.emit(
        "pipeline-log",
        PipelineLogEvent {
            stream: "stdout".to_string(),
            line: line.into(),
        },
    );
}

pub fn terminate_process_tree(pid: u32) -> Result<(), String> {
    if pid == 0 {
        return Ok(());
    }

    #[cfg(target_os = "windows")]
    {
        let mut kill = Command::new("taskkill");
        apply_no_window(&mut kill);
        let output = kill
            .args(["/T", "/F", "/PID", &pid.to_string()])
            .output()
            .map_err(|err| format!("无法启动 taskkill：{err}"))?;
        if !output.status.success() {
            return Err(format!(
                "无法结束视频处理进程树（{}），请重试。",
                output.status
            ));
        }
        Ok(())
    }

    #[cfg(unix)]
    {
        let process_group = format!("-{pid}");
        let output = Command::new("/bin/kill")
            .args(["-TERM", &process_group])
            .output()
            .map_err(|error| format!("无法发送取消信号：{error}"))?;
        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
            return Err(if stderr.is_empty() {
                format!("无法取消任务进程组：{pid}")
            } else {
                stderr
            });
        }
        Ok(())
    }
}

pub fn run_command_streaming(
    app: tauri::AppHandle,
    mut command: Command,
    process_state: PipelineProcessState,
    parser: &mut StdoutMetricsParser,
    output_dir: &str,
) -> Result<CommandRunResult, String> {
    // The desktop owns the parent directory even if the engine is forcibly stopped.
    let workspace = tempfile::Builder::new()
        .prefix(".editing-")
        .tempdir_in(output_dir)
        .map_err(|e| format!("无法在输出目录创建临时文件夹：{e}"))?;
    let _record =
        app.path().app_local_data_dir().ok().and_then(|dir| {
            super::workspace::track(&dir.join("pending-work"), workspace.path()).ok()
        });
    command
        .arg("--temp-dir")
        .arg(workspace.path())
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    apply_no_window(&mut command);

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }

    let mut child = command
        .spawn()
        .map_err(|error| format!("无法启动视频处理流程：{error}"))?;

    if process_state.register_child(child.id()) && terminate_process_tree(child.id()).is_err() {
        let _ = child.kill();
    }

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "无法读取视频处理流程的正常日志。".to_string())?;
    let stderr = child
        .stderr
        .take()
        .ok_or_else(|| "无法读取视频处理流程的错误日志。".to_string())?;

    let stdout_reader = read_stream(app.clone(), "stdout", stdout);
    let stderr_reader = read_stream(app.clone(), "stderr", stderr);

    let status = child
        .wait()
        .map_err(|error| format!("等待视频处理流程结束时出错：{error}"))?;
    process_state.child_finished();

    let (stdout_text, metrics) = stdout_reader
        .join()
        .map_err(|_| "读取 stdout 日志线程异常终止。".to_string())?;
    let (stderr_text, _) = stderr_reader
        .join()
        .map_err(|_| "读取 stderr 日志线程异常终止。".to_string())?;

    *parser = metrics;

    let path = workspace.path().display().to_string();
    if let Err(error) = workspace.close() {
        emit_pipeline_log(
            &app,
            format!("warning: 临时目录清理失败，请检查 {path}（{error}）"),
        );
    }
    Ok(CommandRunResult {
        exit_code: status.code().unwrap_or(-1),
        stdout: stdout_text,
        stderr: stderr_text,
    })
}

fn read_stream<R: Read + Send + 'static>(
    app: tauri::AppHandle,
    stream_name: &'static str,
    reader: R,
) -> thread::JoinHandle<(String, StdoutMetricsParser)> {
    thread::spawn(move || {
        let mut metrics = StdoutMetricsParser::new();
        let mut buffered = BufReader::new(reader);
        let mut output = String::new();
        let mut line_buffer = Vec::new();

        loop {
            line_buffer.clear();
            match buffered.read_until(b'\n', &mut line_buffer) {
                Ok(0) => break,
                Ok(_) => {
                    let line = String::from_utf8_lossy(&line_buffer);
                    let trimmed = line.trim_end_matches(&['\r', '\n'][..]);
                    if stream_name == "stdout" {
                        metrics.parse_line(trimmed);
                    }
                    output.push_str(trimmed);
                    output.push('\n');

                    if output.len() > 512 * 1024 {
                        let mut start = output.len() - 256 * 1024;
                        while !output.is_char_boundary(start) {
                            start += 1;
                        }
                        output.drain(..start);
                    }
                    let _ = app.emit(
                        "pipeline-log",
                        PipelineLogEvent {
                            stream: stream_name.to_string(),
                            line: trimmed.to_string(),
                        },
                    );
                }
                Err(_) => break,
            }
        }
        (output, metrics)
    })
}

#[cfg(all(test, windows))]
#[test]
fn cancellation_releases_workspace_without_removing_existing_files() {
    use std::time::{Duration, Instant};

    let root = tempfile::tempdir().unwrap();
    let existing = root.path().join("previous.mp4");
    std::fs::write(&existing, b"old").unwrap();
    let work = tempfile::tempdir_in(root.path()).unwrap();
    let mut cmd = Command::new("powershell.exe");
    apply_no_window(&mut cmd);
    let mut child = cmd
        .current_dir(work.path())
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference = 'Stop'; $f = [IO.File]::Create('partial.mp4'); Start-Sleep -Seconds 30; $f.Close()",
        ])
        .spawn()
        .unwrap();
    let partial = work.path().join("partial.mp4");
    let start = Instant::now();
    let timeout = Duration::from_secs(15);
    while !partial.exists() && start.elapsed() < timeout {
        if let Some(status) = child.try_wait().unwrap() {
            panic!(
                "PowerShell exited before cancellation after {:?} with {status}, expected {partial:?}",
                start.elapsed()
            );
        }
        thread::sleep(Duration::from_millis(50));
    }
    let ready = partial.exists();
    terminate_process_tree(child.id()).unwrap();
    assert!(!child.wait().unwrap().success());
    assert!(
        ready,
        "PowerShell did not create {partial:?} within {timeout:?}"
    );
    work.close().unwrap();
    assert!(!partial.exists());
    assert_eq!(std::fs::read(existing).unwrap(), b"old");
}
