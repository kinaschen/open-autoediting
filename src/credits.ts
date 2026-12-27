import { version } from "../package.json";
declare const __CREDIT_VERSIONS__: Record<"scene" | "cv" | "numpy" | "tauri", string>;
const versions = __CREDIT_VERSIONS__;
const mac = /Macintosh/.test(window.navigator.userAgent);
const projects = [
  ["PySceneDetect", versions.scene, "镜头切点检测", "BSD-3-Clause",
    "https://www.scenedetect.com/", "https://github.com/Breakthrough/PySceneDetect/blob/v0.7.4/LICENSE"],
  ["FFmpeg", mac ? "9.0.2" : "8.1.1", "视频编解码与合成", mac ? "GPL-2.0+" : "GPL-3.0+",
    "https://ffmpeg.org/", mac ? "https://github.com/FFmpeg/FFmpeg/blob/master/COPYING.GPLv2" : "https://github.com/FFmpeg/FFmpeg/blob/master/COPYING.GPLv3"],
  ["OpenCV", versions.cv, "画面分析与边界检查", "Apache-2.0",
    "https://opencv.org/", "https://opencv.org/license/"],
  ["NumPy", versions.numpy, "图像数据计算", "BSD-3-Clause",
    "https://numpy.org/", "https://numpy.org/doc/stable/license.html"],
  ["Tauri", versions.tauri, "桌面窗口与系统集成", "MIT / Apache-2.0",
    "https://tauri.app/", "https://github.com/tauri-apps/tauri#licenses"],
];

export function about() {
  return `<hr><div class="about-row"><h3><button type="button" data-homepage="https://github.com/kinaschen/open-autoediting" aria-label="在 GitHub 查看混剪工具箱">混剪工具箱</button> <small>${version}</small></h3>
    <button type="button" data-credits aria-haspopup="dialog">开源致谢 ›</button></div><div role="status" data-link-error></div>`;
}

export function credits() {
  return `<dialog id="credits" aria-labelledby="credits-title">
    <div class="card-header"><h2 id="credits-title">开源致谢</h2>
      <button type="button" class="ghost" data-close-credits aria-label="关闭开源致谢">✕</button></div>
    <div class="credits-body">
      <p>感谢以下开源项目及其贡献者，特别感谢 Brandon Castellano 和 PySceneDetect 社区。</p>
      <table aria-label="主要开源组件">
        <thead><tr><th>名称</th><th>版本</th><th>作用</th><th>开源协议</th></tr></thead>
        <tbody>${projects.map(([name, release, purpose, terms, homepage, license]) => `<tr>
          <th scope="row"><button type="button" data-homepage="${homepage}" aria-label="打开 ${name} 官网">${name}</button></th>
          <td>${release}</td><td>${purpose}</td>
          <td><button type="button" data-homepage="${license}" aria-label="查看 ${name} 的 ${terms} 协议">${terms} ↗</button></td>
        </tr>`).join("")}</tbody>
      </table>
      <div role="status" data-link-error></div>
    </div>
  </dialog>`;
}
