import { version as appVersion } from "../package.json";
import { store } from "./state";

const logo = new URL("./logo.svg", import.meta.url).href;
export const modes = { split: "切片", mix: "混剪", fission: "裂变" };

export function header() {
  const disabled = store.running || store.importingVideos ? "disabled" : "";
  return `<header class="topbar">
        <span class="app-name">
          <img src="${logo}" width="32" height="32" alt="">
          混剪工具箱 <small class="app-version">v${appVersion}</small>
        </span>
    <nav class="mode-switch" aria-label="剪辑模式">
      ${Object.entries(modes).map(([key, name]) => `<button type="button" class="mode-btn ${key === store.mode ? "active" : ""}" aria-pressed="${key === store.mode}" data-mode="${key}" ${disabled}>${name}</button>`).join("")}
    </nav>
    <button type="button" data-common ${disabled} aria-haspopup="dialog">
      <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 6h4m4 0h8M2 14h8m4 0h4"/><circle cx="8" cy="6" r="2"/><circle cx="12" cy="14" r="2"/></svg>
      通用设置
    </button>
  </header>`;
}
