import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { FissionResult, PipelineResult, PipelineLogEvent } from "./types";
import { store } from "./state";
import { getCurrentWindow, UserAttentionType } from "@tauri-apps/api/window";

function finishTask() {
  store.finishTask();
  if (!document.hasFocus()) {
    void getCurrentWindow().requestUserAttention(UserAttentionType.Informational).catch(() => {});
  }
}

export async function runPipeline() {
  if (store.pipelineConfig.inputVideos.length === 0 || !store.pipelineConfig.outputRoot) {
    alert(store.mode === "split" ? "请先选择需要切片的视频，再选择输出文件夹。" : "请先选择需要混剪的视频，再选择输出文件夹。");
    return;
  }
  if (store.mode === "mix" && !store.pipelineConfig.smartMix && !store.pipelineConfig.strategy1Enabled && !store.pipelineConfig.strategy2Enabled) {
    alert("请至少选择一种混剪策略。");
    return;
  }

  store.beginTask("准备开始处理…");

  try {
    const result = await invoke<PipelineResult>("run_pipeline", {
      request: {
        ...store.pipelineConfig,
        export: store.exportRequest(),
        splitOnly: store.mode === "split",
      },
    });
    store.setLastResult(result);
  } catch (error) {
    const errorMsg = error instanceof Error ? error.message : String(error);
    store.addLogLine(`❌ 任务异常：${errorMsg}`);
    store.setLastResult({
      exitCode: 1,
      stdout: "",
      stderr: errorMsg,
      batchDir: "",
      mixesDir: "",
      shotsDir: "",
      shotDirs: [],
      requestedMixes: 0,
      generatedMixes: 0,
      strategy1Requested: 0,
      strategy1Generated: 0,
      strategy2Requested: 0,
      strategy2Generated: 0,
      cancelled: false,
    });
  } finally {
    finishTask();
  }
}

export async function runFission() {
  const { encoder, quality } = store.pipelineConfig;
  const config = { ...store.fissionConfig, encoder, quality, export: store.exportRequest() };
  if (!config.openingDir || !config.middleDir || !config.endingDir || !config.outputDir) {
    alert("请先选择开头片段目录、中间片段目录、结尾片段目录和输出目录。");
    return;
  }
  if (!Number.isInteger(config.middleCount) || config.middleCount <= 0 || !Number.isInteger(config.maxVideos) || config.maxVideos <= 0) {
    alert("中间片段数和最多生成视频数必须是大于 0 的整数。");
    return;
  }
  if (config.aspectRatio !== "9:16" && config.aspectRatio !== "16:9") {
    alert("宽高比只能是 9:16 或 16:9。");
    return;
  }
  store.beginTask("准备开始裂变…");
  try {
    const result = await invoke<FissionResult>("run_fission", { request: config });
    store.setLastFissionResult(result);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    store.addLogLine(`error: ${message}`);
    store.setLastFissionResult({ exitCode: 1, stdout: "", stderr: message, outputDir: "", requested: 0, generated: 0, cancelled: false });
  } finally {
    finishTask();
  }
}

export async function cancelPipeline() {
  if (!store.running || store.cancelling) return;
  store.setCancelling(true);
  store.addLogLine("正在取消任务，请稍候…");
  try {
    await invoke("cancel_pipeline");
  } catch (error) {
    store.setCancelling(false);
    alert(`无法取消任务：${error}`);
  }
}

listen<PipelineLogEvent>("pipeline-log", (event) => {
  if (!store.running) return;
  const { stream, line } = event.payload;
  const progressMatch = line.match(/^mix_progress:\s*(\d+)\/(\d+)\s+(\d+)$/);
  if (progressMatch) {
    const index = Number(progressMatch[1]);
    store.mixProgressTotal = Number(progressMatch[2]);
    const nextPercent = Math.max(0, Math.min(100, Number(progressMatch[3])));
    store.updateProgress(index, nextPercent);
    return;
  }
  const fissionProgressMatch = line.match(/^fission_progress:\s*(\d+)\/(\d+)\s+(\d+)$/);
  if (fissionProgressMatch) {
    store.fissionProgressTotal = Number(fissionProgressMatch[2]);
    store.updateFissionProgress(Number(fissionProgressMatch[1]), Math.max(0, Math.min(100, Number(fissionProgressMatch[3]))));
    return;
  }
  store.addLogLine(stream === "stderr" ? `error: ${line}` : line);
}).catch(() => {});
