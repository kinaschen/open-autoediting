import { store } from "./state";
import type { PipelineRequest } from "./types";
import { escapeHtml } from "./html";

const presets = {
  精细: [32, 1, 1.2, 3],
  标准: [50, 1.6, 2, 5],
  宽松: [65, 2.5, 3, 5],
};
const splitKeys = ["threshold", "minSceneLen", "mergeShorterThan", "boundaryDedupeFrames"] as const;
const encoders: Record<string, string> = {
  auto: "自动选择", libx264: "CPU 软件编码", h264_nvenc: "NVIDIA 硬件加速",
  h264_amf: "AMD 硬件加速", h264_qsv: "Intel 硬件加速", h264_videotoolbox: "macOS 硬件加速",
};
const qualities: Record<string, string> = { fast: "速度优先", balanced: "均衡", quality: "高画质" };
const config = store.pipelineConfig;
const fission = store.fissionConfig;

export function presetName() {
  return Object.entries(presets).find(([, values]) =>
    splitKeys.every((key, i) => config[key] === values[i]))?.[0] ?? "自定义";
}

export function applyPreset(name: string) {
  const values = presets[name as keyof typeof presets];
  splitKeys.forEach((key, i) => { config[key] = values[i]; });
}

type NumberKey = { [K in keyof PipelineRequest]: PipelineRequest[K] extends number ? K : never }[keyof PipelineRequest];
function field(key: NumberKey | "fissionMiddleCount" | "fissionMaxVideos", label: string, unit: string, min = 1, step = 1) {
  const value = key === "fissionMiddleCount" ? fission.middleCount : key === "fissionMaxVideos" ? fission.maxVideos
    : key === "maxSourceRatio" ? Number((config[key] * 100).toFixed(6)) : config[key];
  return `<label class="param"><span>${label}</span><span class="number-box">
    <input type="number" id="${key}" data-number min="${min}" step="${step}" ${key === "maxSourceRatio" ? 'max="100"' : step === 1 ? 'max="4294967295"' : ""} required value="${escapeHtml(String(value))}">
    <small>${unit}</small></span></label>`;
}

function splitSettings() {
  return `<div class="group">
    <div class="section-label">切片预设</div>
    <div class="segments">${Object.keys(presets).map(name => `<button type="button" data-preset="${name}" aria-pressed="${presetName() === name}">${name}</button>`).join("")}</div>
    <p>切片和混剪共用这些设置。</p>
  </div>
  <div class="group">
    ${field("threshold","镜头检测阈值","",0.1,0.1)}
    <input type="range" id="sensitivity" min="1" max="100" step="0.1" value="${Number(config.threshold)}" aria-label="镜头检测阈值滑杆">
    <div class="scale"><span>更多切点</span><span>更少切点</span></div>
  </div>
  <div class="group">
    <div class="pair">${field("minSceneLen","最短镜头","秒",0.1,0.1)}${field("mergeShorterThan","合并短于","秒",0,0.1)}</div>
    <p>短于合并时长的片段会并入相邻镜头，设为 0 可关闭。</p>
  </div>
  <div class="group">${field("boundaryDedupeFrames","边界去重","帧",0)}
    <p>减少相邻镜头交界处的重复画面。</p>
  </div>`;
}

function strategy(first: boolean) {
  const enabled = first ? config.strategy1Enabled : config.strategy2Enabled;
  return `<section class="strategy">
    <label class="check"><input type="checkbox" id="strategy${first ? 1 : 2}Enabled" ${enabled ? "checked" : ""}>
      ${first ? "固定首尾" : "固定开头"}<small>${first ? "开头 → 随机中间 → 结尾" : "开头 → 随机主体"}</small></label>
    <fieldset class="pair" ${enabled ? "" : "disabled"}>
      ${field(first ? "strategy1Count" : "strategy2Count","生成条数","条")}
      ${first ? field("middleCount","中间片段数","个") : field("bodyCount","主体片段数","个")}
    </fieldset></section>`;
}

function mixSettings() {
  return `${strategy(true)}${strategy(false)}
    <div class="group rules"><h3>成片规则</h3>
      <div class="pair">${field("minDuration","最短成片","秒",0.1,0.1)}${field("maxDuration","最长成片","秒",0.1,0.1)}</div>
      <div class="pair">${field("minClipDuration","最短素材","秒",0,0.1)}${field("minSources","最少来源","个")}</div>
      ${field("maxSourceRatio","单来源片段占比上限","%",0.01,0.01)}
    </div>
    <details class="shared-split"><summary>切片设置 <span data-split-summary></span></summary>${splitSettings()}</details>`;
}

function fissionSettings() {
  return `<div class="group"><div class="section-label">输出比例</div>
    <div class="segments">${(["9:16", "16:9"] as const).map(ratio => `<button type="button" data-ratio="${ratio}" aria-pressed="${fission.aspectRatio === ratio}">
      ${ratio === "9:16" ? "9:16 竖屏" : "16:9 横屏"}</button>`).join("")}</div>
    <p>输出尺寸 · <span data-resolution></span></p></div>
    <div class="group">${field("fissionMiddleCount","中间片段数","个")}<p>每条视频从中间目录选取的片段数量。</p></div>
    <div class="group">${field("fissionMaxVideos","最多生成","条")}<p>实际生成数量取决于可用素材组合。</p></div>`;
}

export function parameters() {
  return `<section class="card parameters">
    <div class="card-header"><h2>${store.mode === "mix" ? "混剪策略" : store.mode === "split" ? "切片设置" : "裂变设置"}</h2>
      <button type="button" class="ghost reset" data-reset>恢复默认</button></div>
    <div class="param-body">${store.mode === "mix" ? mixSettings() : store.mode === "split" ? splitSettings() : fissionSettings()}</div>
    <div role="alert" id="validation"></div>
  </section>`;
}

export function drawer() {
  return `<dialog id="common" aria-labelledby="common-title">
    <div class="card-header"><h2 id="common-title">通用设置</h2><button type="button" class="ghost" data-close aria-label="关闭设置">✕</button></div>
    <div class="drawer-body">
      <h3>视频编码</h3>
      <label class="param">编码器<select id="encoder">${Object.entries(encoders).map(([id, name]) => `<option value="${id}" ${config.encoder === id ? "selected" : ""}>${name}</option>`).join("")}</select></label>
      <div class="recommendation">
        <div data-system="auto" role="status">正在使用 FFmpeg 试编码…</div>
        <dl class="hardware" aria-label="系统概述" hidden>
          <dt>处理器</dt><dd data-system="cpu">检测中…</dd>
          <dt>核显</dt><dd data-system="integrated">检测中…</dd>
          <dt>独显</dt><dd data-system="discrete">检测中…</dd>
        </dl>
        <div data-system="other"></div>
      </div>
      <div class="section-label">输出质量</div>
      <div class="segments">${Object.entries(qualities).map(([id,name]) => `<button type="button" data-quality="${id}" aria-pressed="${config.quality === id}">${name}</button>`).join("")}</div>
      <hr><label class="check"><input type="checkbox" id="developer-mode" ${store.exportOptions.developerMode ? "checked" : ""}>开发者模式</label>
      <p>额外导出 CSV 和 JSON 到“开发者报告”目录。报告可能包含本地素材路径。</p>
    </div>
    <div class="drawer-footer"><button type="button" data-reset-common>恢复通用默认值</button><button type="button" class="run-btn" data-close>完成</button></div>
  </dialog>`;
}

export function summary() {
  if (store.mode === "fission") return `${fission.aspectRatio} ${fission.aspectRatio === "9:16" ? "竖屏" : "横屏"} · 中间 ${fission.middleCount} 个片段 · 最多生成 ${fission.maxVideos} 条`;
  const count = (config.strategy1Enabled ? config.strategy1Count : 0) + (config.strategy2Enabled ? config.strategy2Count : 0);
  const detail = store.mode === "mix" ? `计划生成 ${count} 条 · ${config.minDuration}–${config.maxDuration} 秒`
    : `${presetName()}切片 · ${encoders[config.encoder]} · ${qualities[config.quality]}`;
  return `已选 ${config.inputVideos.length} 个视频 · ${detail}`;
}
