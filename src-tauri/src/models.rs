use serde::{Deserialize, Serialize};

#[derive(Debug, Deserialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct PipelineRequest {
    #[serde(default)]
    pub export: ExportOptions,
    pub input_videos: Vec<String>,
    pub output_root: String,
    #[serde(default)]
    pub smart_split: bool,
    pub threshold: f64,
    pub min_scene_len: f64,
    pub merge_shorter_than: f64,
    pub boundary_dedupe_frames: u32,
    #[serde(default)]
    pub smart_mix: bool,
    #[serde(default)]
    pub mix_count: u32,
    pub strategy1_enabled: bool,
    pub strategy2_enabled: bool,
    pub strategy1_count: u32,
    pub strategy2_count: u32,
    pub middle_count: u32,
    pub body_count: u32,
    pub min_duration: f64,
    pub max_duration: f64,
    pub min_clip_duration: f64,
    pub min_sources: u32,
    pub max_source_ratio: f64,
    pub encoder: String,
    pub quality: String,
    pub seed: u64,
    pub split_only: bool,
}

#[derive(Debug, Serialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct PipelineResult {
    pub exit_code: i32,
    pub stdout: String,
    pub stderr: String,
    pub batch_dir: String,
    pub mixes_dir: String,
    pub shots_dir: String,
    pub shot_dirs: Vec<String>,
    pub requested_mixes: u32,
    pub generated_mixes: u32,
    pub strategy1_requested: u32,
    pub strategy1_generated: u32,
    pub strategy2_requested: u32,
    pub strategy2_generated: u32,
    pub cancelled: bool,
}

#[derive(Debug, Deserialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct FissionRequest {
    #[serde(default)]
    pub export: ExportOptions,
    pub opening_dir: String,
    pub middle_dir: String,
    pub ending_dir: String,
    pub output_dir: String,
    pub middle_count: u32,
    pub max_videos: u32,
    pub aspect_ratio: String,
    pub target_width: u32,
    pub encoder: String,
    pub quality: String,
}

#[derive(Debug, Serialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct FissionResult {
    pub exit_code: i32,
    pub stdout: String,
    pub stderr: String,
    pub output_dir: String,
    pub requested: u32,
    pub generated: u32,
    pub cancelled: bool,
}

#[derive(Debug, Deserialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct ThumbnailRequest {
    pub videos: Vec<String>,
}

#[derive(Debug, Serialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct ThumbnailResult {
    pub video: String,
    pub thumbnail: String,
    pub error: String,
}

#[derive(Debug, Serialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct PipelineLogEvent {
    pub stream: String,
    pub line: String,
}

#[derive(Debug)]
pub struct CommandRunResult {
    pub exit_code: i32,
    pub stdout: String,
    pub stderr: String,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum StructuredLogEvent {
    Log {
        message: String,
    },
    Progress {
        job: String,
        current: u32,
        total: u32,
        percent: f64,
    },
    BatchInfo {
        batch_dir: String,
        shots_dir: String,
        mixes_dir: String,
    },
}

#[derive(Debug, Deserialize, Clone, Default)]
#[serde(rename_all = "camelCase", default)]
pub struct ExportOptions {
    pub file_prefix: String,
    pub developer_mode: bool,
}
