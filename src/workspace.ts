import { escapeHtml } from "./html";
import { store } from "./state";
import { renderVideoList } from "./videos";
import { modes } from "./header";

export const folders = { openingDir: "开头素材", middleDir: "中间素材", endingDir: "结尾素材", outputDir: "输出目录" };
export type Directory = keyof typeof folders | "outputRoot";

export function directory(key: Directory) {
  return key === "outputRoot" ? store.pipelineConfig.outputRoot : store.fissionConfig[key];
}

export function setDirectory(key: Directory, value: string) {
  if (key === "outputRoot") store.pipelineConfig.outputRoot = value;
  else store.fissionConfig[key] = value;
  store.saveConfigToStorage();
}

function pathField(key: Directory) {
  const recent = key === "outputRoot" && store.recentOutputs.length;
  return `<div class="path-input">
    <input type="text" aria-label="${key === "outputRoot" ? "输出目录" : folders[key]}" placeholder="选择或输入目录…" value="${escapeHtml(directory(key))}" data-dir="${key}"
      ${key === "outputRoot" ? 'data-key="outputRoot"' : `data-fission-key="${key}"`}>
    ${recent ? `<select id="recent-output-select" aria-label="最近输出目录"><option value="">最近使用</option>
      ${store.recentOutputs.map(path => `<option value="${escapeHtml(path)}">${escapeHtml(path)}</option>`).join("")}</select>` : ""}
    <button type="button" data-pick="${key}">选择</button>
  </div>`;
}

export function sources() {
  const count = store.pipelineConfig.inputVideos.length;
  const fission = store.mode === "fission";
  return `<section class="card sources ${store.videoDropActive ? "drop-active" : ""}" data-video-card>
    ${fission ? `<div class="card-header"><h2>裂变素材</h2><small>开头 + 中间 + 结尾</small></div>
      <div class="folder-list">${(["openingDir","middleDir","endingDir"] as const).map((key,i) => `<div>
        <h3><span class="folder-index">0${i+1}</span>${folders[key]}</h3>${pathField(key)}
      </div>`).join("")}</div>` :
    `<div class="card-header">
      <h2>视频素材 <span class="counter">${count}</span></h2>
      <div class="row gap-8">
        <button type="button" data-pick-videos>＋ 视频</button>
        <button type="button" data-pick-video-folder>＋ 文件夹</button>
        <button type="button" class="ghost" data-clear-videos ${count ? "" : "disabled"}>清空</button>
      </div>
    </div>
    ${renderVideoList()}
    ${count ? '<button type="button" class="more-videos" data-pick-videos>＋ 继续添加视频，或拖入文件夹</button>' : ""}`}
    <div class="destination">
      <h3>输出目录 <small id="disk"></small></h3>
      ${pathField(fission ? "outputDir" : "outputRoot")}
      <label class="prefix-row">文件前缀<input id="file-prefix" maxlength="64" value="${escapeHtml(store.prefixes[store.mode])}" placeholder="可选，留空自动命名">
        <small id="name-example"></small></label>
    </div>
  </section>`;
}

export function taskBar() {
  return `<footer class="taskbar">
    <div class="summary" role="status"><span class="dot"></span><span id="summary"></span></div>
    ${store.running ? '<button class="run-btn" data-reopen-process-modal>查看进度</button>' :
    `<button class="run-btn" data-run disabled>${store.importingVideos ? "扫描视频中…" : "开始" + modes[store.mode]}</button>`}
  </footer>`;
}
