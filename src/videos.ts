import { invoke, isTauri } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import type { DragDropEvent } from "@tauri-apps/api/webview";
import type { ThumbnailResult, VideoImportResult } from "./types";
import { escapeHtml } from "./html";
import { store } from "./state";

let notice = "";
let warnings: string[] = [];

function fileName(path: string) {
  return path.split(/[\\/]/).pop() || path;
}

async function pickVideos() {
  const selected = await open({
    directory: false,
    multiple: true,
    filters: [{ name: "MP4 视频", extensions: ["mp4"] }],
  });
  const paths = Array.isArray(selected) ? selected : typeof selected === "string" ? [selected] : [];
  if (paths.length > 0) await importVideoPaths(paths);
}

async function pickVideoFolder() {
  const selected = await open({ directory: true, multiple: true });
  const paths = Array.isArray(selected) ? selected : typeof selected === "string" ? [selected] : [];
  if (paths.length > 0) await importVideoPaths(paths);
}

async function importVideoPaths(paths: string[]) {
  if (store.running || store.importingVideos || paths.length === 0) return;
  store.importingVideos = true;
  warnings = [];
  notice = "正在扫描视频和子文件夹…";
  store.notify();
  try {
    const result = await invoke<VideoImportResult>("collect_input_videos", { paths });
    const added = mergeVideoPaths(result.videos);
    warnings = result.warnings;
    const skipped = result.videos.length - added.length;
    notice = !result.videos.length ? "没有找到 MP4 视频，请检查文件或子文件夹。"
      : !added.length ? "这些视频已在素材列表中。"
      : `已添加 ${added.length} 个视频${skipped ? `，跳过 ${skipped} 个重复项` : ""}`;
  } catch (error) {
    notice = `导入失败：${String(error)}`;
  } finally {
    store.importingVideos = false;
    store.notify();
  }
}

function mergeVideoPaths(paths: string[]) {
  const existing = new Set(store.pipelineConfig.inputVideos);
  const added = [...new Set(paths)].filter(path => !existing.has(path));
  if (added.length) {
    store.setConfigQuiet("inputVideos", [...existing, ...added]);
    added.forEach(path => store.thumbnailLoading.add(path));
    void drainThumbnails();
  }
  return added;
}

// A single queue also bounds concurrency across overlapping folder imports.
let generating = false;
async function drainThumbnails() {
  if (generating) return;
  generating = true;
  try {
    while (store.thumbnailLoading.size) {
      const videos: string[] = [];
      for (const path of store.thumbnailLoading) {
        videos.push(path);
        if (videos.length === 4) break;
      }
      let results: ThumbnailResult[] = [];
      try {
        results = await invoke<ThumbnailResult[]>("generate_thumbnails", { request: { videos } });
      } catch {
        // A failed batch must not prevent the remaining previews from loading.
      }
      for (const path of videos) {
        if (!store.thumbnailLoading.delete(path)) continue;
        const thumbnail = results.find(item => item.video === path)?.thumbnail;
        if (thumbnail) store.thumbnails.set(path, thumbnail);
        const index = store.pipelineConfig.inputVideos.indexOf(path);
        const slot = document.querySelector(`[data-thumb="${index}"]`);
        if (slot) slot.innerHTML = renderThumbnail(path);
      }
    }
  } finally {
    generating = false;
  }
}

function removeVideos(paths: string[]) {
  notice = "";
  warnings = [];
  const removed = new Set(paths);
  for (const path of removed) {
    store.thumbnails.delete(path);
    store.thumbnailLoading.delete(path);
  }
  store.setConfig("inputVideos", store.pipelineConfig.inputVideos.filter(path => !removed.has(path)));
}

export function clearVideos() {
  removeVideos(store.pipelineConfig.inputVideos);
}

function importStatus() {
  return `<div class="import-status" role="status">${escapeHtml(notice)}</div>
    ${warnings.length ? `<details class="import-warnings"><summary>有 ${warnings.length} 项无法读取</summary>
      ${warnings.map(line => `<div>${escapeHtml(line)}</div>`).join("")}</details>` : ""}`;
}

function renderThumbnail(path: string) {
  const thumbnail = store.thumbnails.get(path);
  if (thumbnail) {
    return `<img class="thumb" src="${escapeHtml(thumbnail)}" alt="" />`;
  }
  if (store.thumbnailLoading.has(path)) {
    return `<div class="thumb-placeholder">生成中</div>`;
  }
  return `<div class="thumb-placeholder">MP4</div>`;
}

export function renderVideoList() {
  if (store.pipelineConfig.inputVideos.length === 0) {
    return `
      ${importStatus()}
      <button type="button" class="empty-drop" data-pick-videos>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/></svg>
        <span><strong>点击选择视频，或拖入文件夹</strong><small>支持批量导入 MP4，自动扫描子文件夹</small></span>
      </button>
    `;
  }
  return `
    ${importStatus()}
    <ul class="video-list" aria-label="已选视频">
      ${store.pipelineConfig.inputVideos.map((path, i) => `
        <li class="video-item">
          <div class="thumb-wrap" data-thumb="${i}">
            ${renderThumbnail(path)}
          </div>
          <div class="video-meta">
            <strong>${escapeHtml(fileName(path))}</strong>
            <span class="path" title="${escapeHtml(path)}">${escapeHtml(path)}</span>
          </div>
          <button type="button" class="icon-btn remove-btn" data-remove-video="${i}" title="移除" aria-label="移除 ${escapeHtml(fileName(path))}">✕</button>
        </li>
      `).join("")}
    </ul>
  `;
}

export function bindVideoControls() {
  document.querySelectorAll("[data-pick-videos]").forEach(button => button.addEventListener("click", pickVideos));
  document.querySelector("[data-pick-video-folder]")?.addEventListener("click", pickVideoFolder);
  document.querySelector("[data-clear-videos]")?.addEventListener("click", clearVideos);
  document.querySelectorAll<HTMLButtonElement>("[data-remove-video]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.removeVideo);
      const path = store.pipelineConfig.inputVideos[i];
      if (path) removeVideos([path]);
    });
  });
}

if (isTauri()) getCurrentWindow().onDragDropEvent((event: { payload: DragDropEvent }) => {
  if (store.running || store.importingVideos || store.mode === "fission" || document.querySelector("#common[open]")) return;
  const { type } = event.payload;
  const active = type === "over" || type === "enter";
  if (store.videoDropActive !== active) {
    store.videoDropActive = active;
    document.querySelector("[data-video-card]")?.classList.toggle("drop-active", active);
  }

  if (type === "drop") {
    void importVideoPaths(event.payload.paths);
  }
}).catch(() => {});
