import { about, credits } from "./credits";
import { pipelineDefaults, store } from "./state";
import type { PipelineRequest } from "./types";
import { escapeHtml } from "./html";

const presets = {
  精细: { threshold: 26, minSceneLen: 0.3, hint: "按镜头细分，保留动作跳剪和快速切换的特写。" },
  智能推荐: { threshold: pipelineDefaults.threshold, minSceneLen: pipelineDefaults.minSceneLen, hint: "按场景切分，尽量保留同一人物的连续讲解和动作。" },
  粗略: { threshold: 60, minSceneLen: 2, hint: "减少切分，尽量保留完整动作和较长的镜头。" },
};
export const encoders: Record<string, string> = {
  auto: "自动选择", libx264: "CPU 软件编码", h264_nvenc: "NVIDIA 硬件加速",
  h264_amf: "AMD 硬件加速", h264_qsv: "Intel 硬件加速", h264_videotoolbox: "macOS 硬件加速",
};
const qualities: Record<string, string> = { fast: "速度优先", balanced: "均衡", quality: "高画质" };
const config = store.pipelineConfig;
const fission = store.fissionConfig;

export function presetName() {
  if (config.smartSplit) return "智能推荐";
  return Object.entries(presets).find(([, preset]) =>
    preset !== presets.智能推荐 && config.threshold === preset.threshold && config.minSceneLen === preset.minSceneLen)?.[0] ?? "自定义";
}

export function presetHint() {
  const preset = presets[presetName() as keyof typeof presets];
  if (preset) return preset.hint;
  return "已手动设置切点。选择上方任一模式可恢复预设参数。";
}

export function applyPreset(name: string) {
  const { threshold, minSceneLen } = presets[name as keyof typeof presets];
  Object.assign(config, { smartSplit: name === "智能推荐", threshold, minSceneLen, mergeShorterThan: 0, boundaryDedupeFrames: 0 });
}

type NumberKey = { [K in keyof PipelineRequest]: PipelineRequest[K] extends number ? K : never }[keyof PipelineRequest];
function field(key: NumberKey | "fissionMiddleCount" | "fissionMaxVideos", label: string, unit: string, min = 1, step = 1) {
  const value = key === "fissionMiddleCount" ? fission.middleCount : key === "fissionMaxVideos" ? fission.maxVideos
    : key === "maxSourceRatio" ? Number((config[key] * 100).toFixed(6)) : config[key];
  return `<label class="param"><span>${label}</span><span class="number-box">
    <input type="number" id="${key}" data-number min="${min}" step="${step}" ${key === "maxSourceRatio" || key === "threshold" ? 'max="100"' : step === 1 ? 'max="4294967295"' : ""} required value="${escapeHtml(String(value))}">
    <small>${unit}</small></span></label>`;
}

function splitOption(key: "mergeShorterThan" | "boundaryDedupeFrames", title: string, hint: string) {
  const enabled = config[key] > 0;
  const merge = key === "mergeShorterThan";
  return `<div class="group split-option">
    <label class="check"><input type="checkbox" data-option="${key}" ${enabled ? "checked" : ""}>${title}</label>
    <p>${hint}</p>
    <fieldset ${enabled ? "" : "hidden disabled"}>
      ${field(key, merge ? "合并短于" : "最多检查", merge ? "秒" : "帧", merge ? 0.1 : 1, merge ? 0.1 : 1)}
    </fieldset>
  </div>`;
}

function splitSettings() {
  return `<div class="group">
    <div class="section-label">切片方式</div>
    <div class="segments">${Object.keys(presets).map(name => `<button type="button" data-preset="${name}" aria-pressed="${presetName() === name}">${name}</button>`).join("")}</div>
    <p data-preset-hint>${presetHint()}</p>
  </div>
  <details class="advanced-split">
    <summary>高级设置 <span data-custom-split></span></summary>
    <div class="group">
      <label class="check"><input type="checkbox" id="manual-cuts" ${config.smartSplit ? "" : "checked"}>手动设置切点</label>
      <p>手动模式按画面变化切分。关闭后恢复智能推荐，切点至少相隔 1 秒。</p>
    </div>
    <fieldset class="manual-fields" ${config.smartSplit ? "hidden disabled" : ""}>
    <div class="group">
    ${field("minSceneLen","最小切点间隔","秒",0.1,0.1)}
    <p>两次切分至少相隔这么久。漏掉短镜头时，先缩短间隔。</p>
  </div>
  <div class="group">
    <label class="section-label" for="sensitivity">切点灵敏度</label>
    <input type="range" id="sensitivity" min="0" max="99.9" step="0.1" value="${100 - config.threshold}">
    <div class="scale"><span>低 · 更少切点</span><span>高 · 更多切点</span></div>
    <details class="threshold-detail"><summary>检测阈值 <span data-threshold></span></summary>
      ${field("threshold","阈值越小，检测越灵敏","",0.1,0.1)}
    </details>
  </div>
    </fieldset>
  ${splitOption("mergeShorterThan", "合并短片段", "切分后再合并过短的片段。要保留快速换镜，请关闭。")}
  ${splitOption("boundaryDedupeFrames", "去除边界重复帧", "仅在相邻切片出现重复画面时开启，可能裁掉静止画面。")}
  </details>`;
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
  return `<div class="group">
      <div class="segments">
        <button type="button" data-mix-mode="smart" aria-pressed="${config.smartMix}">智能混剪</button>
        <button type="button" data-mix-mode="manual" aria-pressed="${!config.smartMix}">手动设置</button>
      </div>
      <p>${config.smartMix ? "按成片时长自动搭配片段，素材不足时可能少于目标条数。" : "分别设置两种策略的生成条数和每条使用的片段数。"}</p>
    </div>
    ${config.smartMix ? field("mixCount","生成条数","条") : strategy(true) + strategy(false)}
    <div class="group rules">
      <div class="pair">${field("minDuration","最短成片","秒",0.1,0.1)}${field("maxDuration","最长成片","秒",0.1,0.1)}</div>
    </div>
    <details class="mix-advanced"><summary>高级设置 <span>片段筛选与来源限制</span></summary>
    <div class="group rules">
      <div class="pair">${field("minClipDuration","最短素材","秒",0,0.1)}${field("minSources","最少来源","个")}</div>
      ${field("maxSourceRatio","单来源片段占比上限","%",0.01,0.01)}
      <p>跳过过短的片段。每个原视频算一个来源，占比按片段数量计算。</p>
    </div></details>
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
    <div class="card-header"><h2>${store.mode === "mix" ? "混剪设置" : store.mode === "split" ? "切片设置" : "裂变设置"}</h2>
      <button type="button" class="ghost reset" data-reset>恢复默认</button></div>
    <div class="param-body">${store.mode === "mix" ? mixSettings() : store.mode === "split" ? splitSettings() : fissionSettings()}</div>
    <div role="alert" id="validation"></div>
  </section>`;
}

export function drawer() {
  return `<dialog id="common" aria-labelledby="common-title">
    <div class="card-header"><h2 id="common-title">通用设置</h2><button type="button" class="ghost" data-close aria-label="关闭设置">✕</button></div>
    <div class="drawer-body">
      <div class="encoder-header"><h3>视频编码</h3><button type="button" class="ghost" data-probe>立即检测</button></div>
      <div class="recommendation">
        <dl class="hardware" aria-label="系统概述" hidden>
          <dt>处理器</dt><dd data-system="cpu">检测中…</dd>
          <dt>核显</dt><dd data-system="integrated">检测中…</dd>
          <dt>独显</dt><dd data-system="discrete">检测中…</dd>
        </dl>
        <div data-system="other"></div>
        <div data-system="auto" role="status">正在使用 FFmpeg 试编码…</div>
      </div>
      <label class="param">编码器<select id="encoder" disabled>
        <option value="auto">自动选择（推荐）</option>
        ${config.encoder === "auto" ? "" : `<option selected value="${escapeHtml(config.encoder)}">${encoders[config.encoder]}</option>`}
      </select></label>
      <div class="section-label">输出质量</div>
      <div class="segments">${Object.entries(qualities).map(([id,name]) => `<button type="button" data-quality="${id}" aria-pressed="${config.quality === id}">${name}</button>`).join("")}</div>
      <hr><label class="check"><input type="checkbox" id="developer-mode" ${store.exportOptions.developerMode ? "checked" : ""}>开发者模式</label>
      <p>额外导出 CSV 和 JSON 到“开发者报告”目录。报告可能包含本地素材路径。</p>
      ${about()}
    </div>
    <div class="drawer-footer"><button type="button" data-reset-common>恢复通用默认值</button><button type="button" class="run-btn" data-close>完成</button></div>
  </dialog>${credits()}`;
}

export function summary() {
  if (store.mode === "fission") return `${fission.aspectRatio} ${fission.aspectRatio === "9:16" ? "竖屏" : "横屏"} · 中间 ${fission.middleCount} 个片段 · 最多生成 ${fission.maxVideos} 条`;
  const count = config.smartMix ? config.mixCount : (config.strategy1Enabled ? config.strategy1Count : 0) + (config.strategy2Enabled ? config.strategy2Count : 0);
  const detail = store.mode === "mix" ? `计划生成 ${count} 条 · ${config.minDuration}–${config.maxDuration} 秒`
    : `${presetName()}切片 · ${encoders[config.encoder]} · ${qualities[config.quality]}`;
  return `已选 ${config.inputVideos.length} 个视频 · ${detail}`;
}
