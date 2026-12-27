import { openUrl } from "@tauri-apps/plugin-opener";
import { invoke } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import { bindVideoControls } from "./videos";
import { runPipeline, runFission, cancelPipeline } from "./tasks";
import { renderProcessModal, renderResult, scheduleTaskUpdate } from "./taskPanel";
import { header } from "./header";
import { directory, sources, taskBar, setDirectory, type Directory } from "./workspace";
import { parameters, drawer, presetName, presetHint, applyPreset, summary } from "./settings";
import { showSystem } from "./system";
import { exportDefaults, pipelineDefaults, store } from "./state";
import type { Mode } from "./types";
import "./styles.css";
import "./workspace.css";

const app = document.querySelector<HTMLDivElement>("#app")!;
const config = store.pipelineConfig;
const fission = store.fissionConfig;
const outputKey = () => store.mode === "fission" ? "outputDir" : "outputRoot";

async function updateDiskSpaceInfo() {
  const disk = document.querySelector<HTMLElement>("#disk");
  if (!disk) return;
  const path = directory(outputKey()).trim();
  disk.textContent = "";
  if (!path) return;
  try {
    const bytes = await invoke<number>("get_disk_free_space", { path });
    if (path !== directory(outputKey()).trim() || !Number.isFinite(bytes)) return;
    disk.textContent = `可用 ${(bytes / 1024 ** 3).toFixed(1)} GB`;
    disk.classList.toggle("low", bytes < 10 * 1024 ** 3);
  } catch { /* A new output path may not exist yet. */ }
}

function validation() {
  const prefix = store.prefixes[store.mode].trim();
  if (/[<>:"/\\|?*]|^\.|\.$|^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(prefix))
    return ["file-prefix", "文件前缀包含无效字符或系统保留名称。"];
  for (const input of app.querySelectorAll<HTMLInputElement>("[data-number]")) {
    if (!input.validity.valid && !input.matches(":disabled")) {
      return [input.id, `请检查“${input.closest("label")?.firstElementChild?.textContent}”的数值范围和精度。`];
    }
  }
  if (store.mode === "mix") {
    if (!config.smartMix && !config.strategy1Enabled && !config.strategy2Enabled) return ["strategy1Enabled", "请至少启用一种混剪策略。"];
    if (config.minDuration > config.maxDuration) return ["maxDuration", "最长成片不能短于最短成片。"];
    if (config.inputVideos.length && config.minSources > config.inputVideos.length)
      return ["", `混剪至少需要 ${config.minSources} 个来源，请再添加 ${config.minSources - config.inputVideos.length} 个视频。`];
    if (config.inputVideos.length && config.inputVideos.length * config.maxSourceRatio < 1)
      return ["maxSourceRatio", "请提高单来源占比上限，或添加更多视频。"];
  }
  return [];
}

function refresh() {
  const stem = config.inputVideos[0]?.split(/[\\/]/).pop()?.replace(/\.mp4$/i, "");
  const fallback = store.mode === "split" ? stem || "视频名" : store.mode === "fission" ? "裂变" : config.strategy1Enabled ? "固定首尾" : "固定开头";
  const example = `${store.prefixes[store.mode].trim() || fallback}_001.mp4`;
  const preview = app.querySelector<HTMLElement>("#name-example")!;
  preview.textContent = preview.title = "示例：" + example;
  const [key, error] = validation();
  app.querySelectorAll("[aria-invalid]").forEach(el => el.removeAttribute("aria-invalid"));
  if (key) {
    const field = document.getElementById(key);
    field?.setAttribute("aria-invalid", "true");
    for (let details = field?.closest("details"); details; details = details.parentElement?.closest("details")) {
      details.open = true;
    }
  }
  app.querySelector("#validation")!.textContent = error || "";
  const ready = store.mode === "fission"
    ? [fission.openingDir, fission.middleDir, fission.endingDir, fission.outputDir].every(path => path.trim())
    : config.inputVideos.length && config.outputRoot.trim();
  const run = app.querySelector<HTMLButtonElement>("[data-run]");
  if (run) run.disabled = !!error || !ready || store.importingVideos || store.running;
  app.querySelector("#summary")!.textContent = summary();
  const resolution = app.querySelector("[data-resolution]");
  if (resolution) resolution.textContent = fission.aspectRatio === "9:16" ? "1080 × 1920" : "1920 × 1080";
  const preset = presetName();
  const label = app.querySelector("[data-split-summary]");
  if (label) label.textContent = config.smartSplit ? preset : `${preset} · 间隔 ${config.minSceneLen} 秒`;
  const custom = app.querySelector("[data-custom-split]");
  if (custom) custom.textContent = [
    preset === "自定义" ? "手动切点" : "",
    config.mergeShorterThan ? "合并" : "",
    config.boundaryDedupeFrames ? "去重" : "",
  ].filter(Boolean).join(" · ");
  const hint = app.querySelector("[data-preset-hint]");
  if (hint) hint.textContent = presetHint();
  const threshold = app.querySelector("[data-threshold]");
  if (threshold) threshold.textContent = String(config.threshold);
  for (const button of app.querySelectorAll<HTMLButtonElement>("[data-preset],[data-quality],[data-ratio]")) {
    const { preset: name, quality, ratio } = button.dataset;
    button.setAttribute("aria-pressed", String(name === preset || quality === config.quality || ratio === fission.aspectRatio));
  }
}

function render() {
  const listOffset = app.querySelector(".video-list")?.scrollTop ?? 0;
  const paramOffset = app.querySelector(".param-body")?.scrollTop ?? 0;
  const mixOpen = app.querySelector<HTMLDetailsElement>(".mix-advanced")?.open;
  const advancedOpen = app.querySelector<HTMLDetailsElement>(".advanced-split")?.open;
  const expanded = app.querySelector<HTMLDetailsElement>(".shared-split")?.open;
  const busy = store.running || store.importingVideos;
  app.innerHTML = `<div class="layout">${header()}
    <fieldset class="workspace" ${busy ? "disabled" : ""}>${sources()}${parameters()}</fieldset>
    ${renderResult()}${taskBar()}</div>${drawer()}${renderProcessModal()}`;
  bindVideoControls();
  const list = app.querySelector(".video-list");
  if (list) list.scrollTop = listOffset;
  const mix = app.querySelector<HTMLDetailsElement>(".mix-advanced");
  if (mix && mixOpen) mix.open = true;
  const split = app.querySelector<HTMLDetailsElement>(".shared-split");
  if (split) split.open = !!expanded;
  const advanced = app.querySelector<HTMLDetailsElement>(".advanced-split");
  if (advanced) advanced.open = !!advancedOpen;
  app.querySelector(".param-body")!.scrollTop = paramOffset;
  const log = app.querySelector(".modal-log");
  if (log) log.scrollTop = log.scrollHeight;
  refresh();
  void updateDiskSpaceInfo();
}

function save() {
  store.saveConfigToStorage();
  refresh();
}

app.addEventListener("input", event => {
  const input = event.target as HTMLInputElement;
  if (input.id === "file-prefix") {
    store.prefixes[store.mode] = input.value;
    return refresh();
  }
  if (input.dataset.dir) {
    setDirectory(input.dataset.dir as Directory, input.value);
    refresh();
    return;
  }
  if (input.id === "sensitivity") {
    const threshold = app.querySelector<HTMLInputElement>("#threshold")!;
    config.threshold = Number((100 - input.valueAsNumber).toFixed(1));
    threshold.value = String(config.threshold);
  } else if (input.hasAttribute("data-number")) {
    if (!input.validity.valid) return refresh();
    const value = input.valueAsNumber;
    if (input.id === "fissionMiddleCount") fission.middleCount = value;
    else if (input.id === "fissionMaxVideos") fission.maxVideos = value;
    else {
      const key = input.id as keyof typeof config;
      if (typeof config[key] === "number") store.setConfigQuiet(key, key === "maxSourceRatio" ? value / 100 : value);
      if (key === "threshold") app.querySelector<HTMLInputElement>("#sensitivity")!.value = (100 - value).toFixed(1);
    }
  } else return;
  save();
});

app.addEventListener("change", event => {
  const input = event.target as HTMLInputElement;
  const key = input.id;
  const option = input.dataset.option;
  if (key === "manual-cuts") {
    config.smartSplit = !input.checked;
    const fields = app.querySelector<HTMLFieldSetElement>(".manual-fields")!;
    fields.hidden = fields.disabled = config.smartSplit;
  } else if (option === "mergeShorterThan" || option === "boundaryDedupeFrames") {
    const fields = input.closest(".split-option")!.querySelector("fieldset")!;
    const number = fields.querySelector("input")!;
    fields.hidden = fields.disabled = !input.checked;
    const fallback = option === "mergeShorterThan" ? Math.max(1, config.minSceneLen + 0.2) : 3;
    config[option] = input.checked ? (number.validity.valid && number.valueAsNumber > 0
      ? number.valueAsNumber : Number(fallback.toFixed(1))) : 0;
    if (input.checked) number.value = String(config[option]);
  } else if (key === "strategy1Enabled" || key === "strategy2Enabled") {
    config[key] = input.checked;
    input.closest(".strategy")!.querySelector("fieldset")!.disabled = !input.checked;
  } else if (key === "encoder") config.encoder = input.value;
  else if (key === "developer-mode") store.exportOptions.developerMode = input.checked;
  else if (key === "recent-output-select" && input.value) {
    setDirectory("outputRoot", input.value);
    render();
    return;
  } else if (input.dataset.dir === outputKey()) {
    void updateDiskSpaceInfo();
  } else return;
  save();
});

store.subscribe(change => change === "task" ? scheduleTaskUpdate() : render());

app.addEventListener("click", async (e) => {
  const target = e.target as Element;

  if ((target as HTMLElement).dataset.modalBg !== undefined) {
    store.setProcessModal(false);
    return;
  }

  const btn = target.closest<HTMLButtonElement>("button");
  if (!btn) return;
  const data = btn.dataset;
  const dialog = app.querySelector<HTMLDialogElement>("#common")!;
  if (data.mode && data.mode !== store.mode && !store.running && !store.importingVideos) {
    store.setMode(data.mode as Mode);
    app.querySelector(".param-body")!.scrollTop = 0;
    return;
  }
  if (data.credits !== undefined || data.closeCredits !== undefined || data.homepage) {
    const credits = app.querySelector<HTMLDialogElement>("#credits")!;
    if (data.closeCredits !== undefined) return credits.close();
    const error = btn.closest("dialog")!.querySelector<HTMLElement>("[data-link-error]")!;
    error.textContent = "";
    if (data.homepage) {
      const url = data.homepage;
      return openUrl(url).catch(() => { error.textContent = "无法打开浏览器，请访问 " + url; });
    }
    credits.showModal();
    credits.querySelector(".credits-body")!.scrollTop = 0;
    return;
  }
  if (data.common !== undefined) {
    dialog.showModal();
    showSystem(dialog, save);
    return;
  }
  if (data.probe !== undefined) {
    showSystem(dialog, save, true);
    return;
  }
  if (data.close !== undefined) return dialog.close();
  if (data.quality) {
    config.quality = data.quality;
    save();
  }
  if (data.ratio === "9:16" || data.ratio === "16:9") {
    fission.aspectRatio = data.ratio;
    save();
  }
  if (data.mixMode) {
    config.smartMix = data.mixMode === "smart";
    store.saveConfigToStorage();
    render();
    return;
  }
  if (data.preset) {
    applyPreset(data.preset);
    store.saveConfigToStorage();
    render();
    return;
  }
  if (data.resetCommon !== undefined) {
    config.encoder = pipelineDefaults.encoder;
    config.quality = pipelineDefaults.quality;
    Object.assign(store.exportOptions, exportDefaults);
    dialog.querySelector<HTMLSelectElement>("#encoder")!.value = config.encoder;
    dialog.querySelector<HTMLInputElement>("#developer-mode")!.checked = false;
    save();
  }
  if (data.reset !== undefined) {
    if (store.mode === "split") applyPreset("智能推荐");
    if (store.mode === "mix") {
      const { smartMix, mixCount, strategy1Enabled, strategy2Enabled, strategy1Count, strategy2Count, middleCount, bodyCount,
        minDuration, maxDuration, minSources, minClipDuration, maxSourceRatio } = pipelineDefaults;
      Object.assign(config, { smartMix, mixCount, strategy1Enabled, strategy2Enabled, strategy1Count, strategy2Count, middleCount,
        bodyCount, minDuration, maxDuration, minSources, minClipDuration, maxSourceRatio });
    }
    if (store.mode === "fission") Object.assign(fission, { middleCount: 3, maxVideos: 50, aspectRatio: "9:16" });
    store.saveConfigToStorage();
    render();
    return;
  }
  if (data.pick) {
    const key = data.pick as Directory;
    const current = directory(key).trim();
    try {
      const selected = await open({ directory: true, multiple: false, defaultPath: current || undefined });
      if (typeof selected === "string") {
        setDirectory(key, selected);
        if (key === "outputRoot") store.addRecentOutput(selected);
        render();
      }
    } catch (err) { alert(`无法选择目录：${err}`); }
    return;
  }
  if (data.run !== undefined && !btn.disabled) {
    if (store.mode !== "fission") store.addRecentOutput(config.outputRoot);
    await (store.mode === "fission" ? runFission() : runPipeline());
    return;
  }


  if (btn.dataset.openPath !== undefined) {
    const path = btn.dataset.openPath;
    if (!path) {
      alert("没有可打开的输出路径。");
      return;
    }
    try {
      await invoke("open_dir", { path });
    } catch (err) {
      alert(`无法打开：${err}`);
    }
    return;
  }

  if (btn.dataset.closeProcessModal !== undefined) {
    store.setProcessModal(false);
    return;
  }

  if (btn.dataset.cancelPipeline !== undefined) {
    await cancelPipeline();
    return;
  }

  if (btn.dataset.reopenProcessModal !== undefined) {
    store.setProcessModal(true);
    return;
  }

  if (btn.dataset.copyLog !== undefined) {
    try {
      await navigator.clipboard.writeText(store.liveLogLines.join("\n"));
      btn.textContent = "已复制";
    } catch {
      btn.textContent = "复制失败，请手动选择";
    }
    setTimeout(() => { btn.textContent = "复制日志"; }, 1500);
    return;
  }
});

render();
