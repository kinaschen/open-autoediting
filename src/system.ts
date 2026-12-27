import { invoke } from "@tauri-apps/api/core";
import { encoders } from "./settings";
import { store } from "./state";

type Overview = { cpu: string; integrated: string[]; discrete: string[]; unknown: string[]; detected: boolean };

const codecs: Record<string, string> = {
  h264_nvenc: "NVIDIA NVENC", h264_amf: "AMD AMF", h264_qsv: "Intel Quick Sync",
  h264_videotoolbox: "Apple VideoToolbox", libx264: "CPU 软件编码",
};

let overview: Promise<Overview> | undefined;
let probe: Promise<string[]> | undefined;

export function showSystem(dialog: HTMLDialogElement, save: () => void, retry = false) {
  if (retry) {
    overview = undefined;
    probe = undefined;
  }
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
  const button = dialog.querySelector<HTMLButtonElement>("[data-probe]")!;
  const select = dialog.querySelector<HTMLSelectElement>("#encoder")!;
  const config = store.pipelineConfig;
  const setOptions = (names: string[]) => {
    select.replaceChildren(...names.map(name => {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name === "auto" ? "自动选择（推荐）" : encoders[name];
      return option;
    }));
    select.value = config.encoder;
  };
  button.disabled = select.disabled = true;
  button.textContent = "检测中…";
  put("auto", "正在使用 FFmpeg 试编码…");
  probe ??= invoke<string[]>("probe_encoder");
  const current = probe;
  current.then(names => {
    if (current !== probe || !dialog.isConnected) return;
    let message = names.length
      ? `检测到 ${names.length} 种可用编码方式，自动选择将使用 ${codecs[names[0]]}。`
      : "没有编码器通过检测，请检查 FFmpeg 和显卡驱动。";
    if (config.encoder !== "auto" && !names.includes(config.encoder)) {
      config.encoder = "auto";
      save();
      message += " 原编码器不可用，已恢复自动选择。";
    }
    setOptions(["auto", ...names]);
    select.disabled = !names.length;
    put("auto", message);
  }).catch(() => {
    if (current !== probe) return;
    probe = undefined;
    setOptions(config.encoder === "auto" ? ["auto"] : ["auto", config.encoder]);
    select.disabled = true;
    put("auto", "检测失败，已保留原设置。请重新检测。");
  }).finally(() => {
    button.disabled = false;
    button.textContent = "重新检测";
  });
}
