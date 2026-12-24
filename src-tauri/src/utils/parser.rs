use crate::models::{FissionResult, PipelineResult, StructuredLogEvent};
use serde_json::Value;

#[derive(Default)]
pub struct StdoutMetricsParser {
    pub batch_dir: String,
    pub shots_dir: String,
    pub mixes_dir: String,
    pub shot_dirs: Vec<String>,
    pub requested_mixes: u32,
    pub generated_mixes: u32,
    pub strategy1_requested: u32,
    pub strategy1_generated: u32,
    pub strategy2_requested: u32,
    pub strategy2_generated: u32,
    pub fission_output: String,
    pub fission_requested: u32,
    pub fission_generated: u32,
}

impl StdoutMetricsParser {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn parse_line(&mut self, line: &str) -> Option<StructuredLogEvent> {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            return None;
        }

        // 优先解析 JSON-Lines 结构化日志
        if trimmed.starts_with('{') && trimmed.ends_with('}') {
            if let Ok(value) = serde_json::from_str::<Value>(trimmed) {
                if let Some(event_type) = value.get("type").and_then(|v| v.as_str()) {
                    match event_type {
                        "progress" => {
                            let job = value
                                .get("job")
                                .and_then(|v| v.as_str())
                                .unwrap_or("")
                                .to_string();
                            let current =
                                value.get("current").and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                            let total =
                                value.get("total").and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                            let percent =
                                value.get("percent").and_then(|v| v.as_f64()).unwrap_or(0.0);
                            return Some(StructuredLogEvent::Progress {
                                job,
                                current,
                                total,
                                percent,
                            });
                        }
                        "batch_info" => {
                            let batch_dir = value
                                .get("batch_dir")
                                .and_then(|v| v.as_str())
                                .unwrap_or("")
                                .to_string();
                            let shots_dir = value
                                .get("shots_dir")
                                .and_then(|v| v.as_str())
                                .unwrap_or("")
                                .to_string();
                            let mixes_dir = value
                                .get("mixes_dir")
                                .and_then(|v| v.as_str())
                                .unwrap_or("")
                                .to_string();
                            self.batch_dir = batch_dir.clone();
                            self.shots_dir = shots_dir.clone();
                            self.mixes_dir = mixes_dir.clone();
                            return Some(StructuredLogEvent::BatchInfo {
                                batch_dir,
                                shots_dir,
                                mixes_dir,
                            });
                        }
                        "log" => {
                            let message = value
                                .get("message")
                                .and_then(|v| v.as_str())
                                .unwrap_or("")
                                .to_string();
                            return Some(StructuredLogEvent::Log { message });
                        }
                        _ => {}
                    }
                }
            }
        }

        // 兼容传统的文本前缀解析
        if let Some(v) = trimmed.strip_prefix("batch: ") {
            self.batch_dir = v.trim().to_string();
        } else if let Some(v) = trimmed.strip_prefix("shots: ") {
            self.shots_dir = v.trim().to_string();
        } else if let Some(v) = trimmed.strip_prefix("mixes: ") {
            self.mixes_dir = v.trim().to_string();
        } else if let Some(v) = trimmed.strip_prefix("shot_dir: ") {
            self.shot_dirs.push(v.trim().to_string());
        } else if let Some(v) = trimmed.strip_prefix("mix_requested: ") {
            self.requested_mixes = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("mix_generated: ") {
            self.generated_mixes = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("strategy1_requested: ") {
            self.strategy1_requested = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("strategy1_generated: ") {
            self.strategy1_generated = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("strategy2_requested: ") {
            self.strategy2_requested = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("strategy2_generated: ") {
            self.strategy2_generated = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("fission_output: ") {
            self.fission_output = v.trim().to_string();
        } else if let Some(v) = trimmed.strip_prefix("fission_requested: ") {
            self.fission_requested = v.trim().parse().unwrap_or(0);
        } else if let Some(v) = trimmed.strip_prefix("fission_generated: ") {
            self.fission_generated = v.trim().parse().unwrap_or(0);
        }

        None
    }

    pub fn into_pipeline_result(
        self,
        exit_code: i32,
        stdout: String,
        stderr: String,
        cancelled: bool,
    ) -> PipelineResult {
        PipelineResult {
            exit_code,
            stdout,
            stderr,
            batch_dir: self.batch_dir,
            mixes_dir: self.mixes_dir,
            shots_dir: self.shots_dir,
            shot_dirs: self.shot_dirs,
            requested_mixes: self.requested_mixes,
            generated_mixes: self.generated_mixes,
            strategy1_requested: self.strategy1_requested,
            strategy1_generated: self.strategy1_generated,
            strategy2_requested: self.strategy2_requested,
            strategy2_generated: self.strategy2_generated,
            cancelled,
        }
    }

    pub fn into_fission_result(
        self,
        exit_code: i32,
        stdout: String,
        stderr: String,
        cancelled: bool,
    ) -> FissionResult {
        FissionResult {
            exit_code,
            stdout,
            stderr,
            output_dir: self.fission_output,
            requested: self.fission_requested,
            generated: self.fission_generated,
            cancelled,
        }
    }
}
