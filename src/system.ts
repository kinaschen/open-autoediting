import { invoke } from "@tauri-apps/api/core";

type Overview = { cpu: string; integrated: string[]; discrete: string[]; unknown: string[]; detected: boolean };

const explanations: Record<string, string> = {
  h264_nvenc: "NVIDIA NVENC · 硬件试编码通过",
  h264_amf: "AMD AMF · 硬件试编码通过",
  h264_qsv: "Intel Quick Sync · 硬件试编码通过",
  h264_videotoolbox: "Apple VideoToolbox · 试编码通过",
  libx264: "CPU 软件编码 · 未通过硬件试编码，libx264 可用",
  unavailable: "没有编码器通过测试，请检查 FFmpeg 和显卡驱动。",
};

let overview: Promise<Overview> | undefined;
let probe: Promise<string> | undefined;

export function showSystem(dialog: HTMLDialogElement) {
  const put = (key: string, text: string) => {
    dialog.querySelector(`[data-system="${key}"]`)!.textContent = text;
  };
  const hardware = dialog.querySelector<HTMLElement>(".hardware")!;
  overview ??= invoke<Overview>("system_overview");
  overview.then(info => {
    hardware.hidden = false;
    const absent = info.detected && !info.unknown.length ? "未检测到" : "无法确认";
    put("cpu", info.cpu || "无法确认");
    put("integrated", info.integrated.join("、") || absent);
    put("discrete", info.discrete.join("、") || absent);
    put("other", info.unknown.length ? "未分类显卡：" + info.unknown.join("、") : "");
  }).catch(() => {
    overview = undefined;
    hardware.hidden = true;
  });
  probe ??= invoke<string>("probe_encoder");
  probe.then(name => put("auto", (explanations[name] && name !== "unavailable" ? "自动选择将使用 " + explanations[name] : explanations[name]) ?? "未能确认，任务启动时将再次检测。"))
    .catch(() => {
      probe = undefined;
      put("auto", "桌面端会试编码，优先使用可用的硬件加速。");
    });
}
