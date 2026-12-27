import type { AspectRatio, FissionRequest, FissionResult, Mode, PipelineRequest, PipelineResult } from "./types";

export const exportDefaults = {
  developerMode: false,
};

export const pipelineDefaults = {
    smartSplit: true,
    threshold: 40,
    minSceneLen: 1,
    mergeShorterThan: 0,
    boundaryDedupeFrames: 0,
    smartMix: true,
    mixCount: 16,
    strategy1Enabled: true,
    strategy2Enabled: true,
    strategy1Count: 8,
    strategy2Count: 8,
    middleCount: 3,
    bodyCount: 4,
    minDuration: 16,
    maxDuration: 32,
    minClipDuration: 1.2,
    minSources: 2,
    maxSourceRatio: 0.75,
    encoder: "auto",
    quality: "quality",
    seed: 20260626,
    splitOnly: false,
};

function savedAspectRatio(): AspectRatio {
  return localStorage.getItem("fissionAspectRatio") === "16:9" ? "16:9" : "9:16";
}

export type StateSubscriber = (change: "page" | "task") => void;

export class AppStore {
  mode: Mode = "split";
  running = false;
  renderStarted = 0;
  skippedInputs = 0;
  spaceWarning = "";
  importingVideos = false;
  cancelling = false;
  lastResult: PipelineResult | null = null;
  lastFissionResult: FissionResult | null = null;
  showProcessModal = false;
  liveLogLines: string[] = [];
  mixProgressTotal = 0;
  mixProgress = new Map<number, number>();
  fissionProgressTotal = 0;
  fissionProgress = new Map<number, number>();
  videoDropActive = false;
  thumbnails = new Map<string, string>();
  thumbnailLoading = new Set<string>();
  fissionConfig: Omit<FissionRequest, "encoder" | "quality"> = {
    openingDir: "",
    middleDir: "",
    endingDir: "",
    outputDir: localStorage.getItem("fissionOutputDir") || localStorage.getItem("outputRoot") || "",
    middleCount: 3,
    maxVideos: 50,
    aspectRatio: savedAspectRatio(),
    targetWidth: 1080,
    ...this.loadSavedConfig("fissionSettings"),
  };

  private loadSavedConfig(key = "savedPipelineConfig") {
    try {
      const saved = localStorage.getItem(key);
      const values = saved ? JSON.parse(saved) : {};
      delete values.cache;
      if (key === "savedPipelineConfig" && values.smartMix === undefined) {
        const manual = ["strategy1Enabled", "strategy2Enabled", "strategy1Count", "strategy2Count",
          "middleCount", "bodyCount"] as const;
        values.smartMix = !manual.some(k => values[k] !== undefined && values[k] !== pipelineDefaults[k]);
      }
      // Upgrade the old default only. Keep manually tuned settings on existing machines.
      if (key === "savedPipelineConfig" && values.smartSplit === undefined && values.threshold !== undefined) {
        const oldDefault = values.threshold === 50 && values.minSceneLen === 1.6 &&
          values.mergeShorterThan === 2 && values.boundaryDedupeFrames === 5;
        if (oldDefault) {
          for (const item of ["threshold", "minSceneLen", "mergeShorterThan", "boundaryDedupeFrames"]) delete values[item];
        } else {
          values.smartSplit = false;
        }
      }
      return values;
    } catch {
      return {};
    }
  }

  exportOptions: typeof exportDefaults = { developerMode: this.loadSavedConfig("exportOptions").developerMode === true };
  prefixes: Record<Mode, string> = { split: "", mix: "", fission: "" };

  exportRequest() {
    return { ...this.exportOptions, filePrefix: this.prefixes[this.mode].trim() };
  }

  pipelineConfig: PipelineRequest = {
    inputVideos: [],
    outputRoot: localStorage.getItem("outputRoot") || "",
    ...pipelineDefaults,

    ...this.loadSavedConfig(),
  };

  private subscribers: Set<StateSubscriber> = new Set();

  subscribe(fn: StateSubscriber) {
    this.subscribers.add(fn);
    return () => this.subscribers.delete(fn);
  }

  notify(change: "page" | "task" = "page") {
    for (const fn of this.subscribers) {
      fn(change);
    }
  }

  recentOutputs: string[] = JSON.parse(localStorage.getItem("recentOutputs") || "[]");

  addRecentOutput(path: string) {
    if (!path || !path.trim()) return;
    const clean = path.trim();
    this.recentOutputs = [clean, ...this.recentOutputs.filter((p) => p !== clean)].slice(0, 5);
    localStorage.setItem("recentOutputs", JSON.stringify(this.recentOutputs));
  }

  setConfig<K extends keyof PipelineRequest>(key: K, value: PipelineRequest[K]) {
    this.pipelineConfig[key] = value;
    this.saveConfigToStorage();
    this.notify();
  }

  setConfigQuiet<K extends keyof PipelineRequest>(key: K, value: PipelineRequest[K]) {
    this.pipelineConfig[key] = value;
  }

  saveConfigToStorage() {
    try {
      localStorage.setItem("exportOptions", JSON.stringify(this.exportOptions));
      localStorage.setItem("fissionSettings", JSON.stringify(this.fissionConfig));
      const toSave = { ...this.pipelineConfig, inputVideos: [] };
      localStorage.setItem("savedPipelineConfig", JSON.stringify(toSave));
    } catch { /* Storage may be unavailable. Keep settings in memory. */ }
  }

  setMode(mode: Mode) {
    this.mode = mode;
    this.lastResult = null;
    this.lastFissionResult = null;
    this.notify();
  }

  beginTask(message: string) {
    this.running = true;
    this.renderStarted = 0;
    this.skippedInputs = 0;
    this.spaceWarning = "";
    this.cancelling = false;
    if (this.mode === "fission") this.lastFissionResult = null;
    else this.lastResult = null;
    this.showProcessModal = true;
    this.liveLogLines = [message];
    this.mixProgress.clear();
    this.mixProgressTotal = 0;
    this.fissionProgress.clear();
    this.fissionProgressTotal = 0;
    this.notify();
  }

  finishTask() {
    this.running = false;
    this.cancelling = false;
    this.notify();
  }

  setCancelling(cancelling: boolean) {
    this.cancelling = cancelling;
    this.notify();
  }

  setLastResult(result: PipelineResult | null) {
    this.lastResult = result;
    this.notify();
  }

  setLastFissionResult(result: FissionResult | null) {
    this.lastFissionResult = result;
    this.notify();
  }

  setProcessModal(show: boolean) {
    this.showProcessModal = show;
    this.notify();
  }

  addLogLine(line: string) {
    if (line.startsWith("warning: 已跳过素材")) this.skippedInputs++;
    if (line.startsWith("warning: 空间可能不足")) this.spaceWarning = line.slice(9);
    this.liveLogLines.push(line);
    if (this.liveLogLines.length > 2000) this.liveLogLines.splice(0, 500);
    this.notify("task");
  }

  updateFissionProgress(jobIndex: number, percent: number) {
    if (!this.renderStarted) this.renderStarted = Date.now();
    this.fissionProgress.set(jobIndex, percent);
    this.notify("task");
  }

  updateProgress(jobIndex: number, percent: number) {
    if (!this.renderStarted) this.renderStarted = Date.now();
    this.mixProgress.set(jobIndex, percent);
    this.notify("task");
  }
}

export const store = new AppStore();
