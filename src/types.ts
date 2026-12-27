export type Mode = "mix" | "split" | "fission";

export type VideoImportResult = { videos: string[]; warnings: string[] };

export type PipelineRequest = {
  inputVideos: string[];
  outputRoot: string;
  smartSplit: boolean;
  threshold: number;
  minSceneLen: number;
  mergeShorterThan: number;
  boundaryDedupeFrames: number;
  smartMix: boolean;
  mixCount: number;
  strategy1Enabled: boolean;
  strategy2Enabled: boolean;
  strategy1Count: number;
  strategy2Count: number;
  middleCount: number;
  bodyCount: number;
  minDuration: number;
  maxDuration: number;
  minClipDuration: number;
  minSources: number;
  maxSourceRatio: number;
  encoder: string;
  quality: string;
  seed: number;
  splitOnly: boolean;
};

export type PipelineResult = {
  exitCode: number;
  stdout: string;
  stderr: string;
  batchDir: string;
  mixesDir: string;
  shotsDir: string;
  shotDirs: string[];
  requestedMixes: number;
  generatedMixes: number;
  strategy1Requested: number;
  strategy1Generated: number;
  strategy2Requested: number;
  strategy2Generated: number;
  cancelled: boolean;
};

export type ThumbnailResult = {
  video: string;
  thumbnail: string;
  error: string;
};

export type PipelineLogEvent = {
  stream: "stdout" | "stderr";
  line: string;
};

export type AspectRatio = "9:16" | "16:9";

export type FissionRequest = {
  openingDir: string;
  middleDir: string;
  endingDir: string;
  outputDir: string;
  middleCount: number;
  maxVideos: number;
  aspectRatio: AspectRatio;
  targetWidth: number;
  encoder: string;
  quality: string;
};

export type FissionResult = {
  exitCode: number;
  stdout: string;
  stderr: string;
  outputDir: string;
  requested: number;
  generated: number;
  cancelled: boolean;
};
