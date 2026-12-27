import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { JSDOM } from "jsdom";
import { mockIPC, mockWindows } from "@tauri-apps/api/mocks";
import { emit } from "@tauri-apps/api/event";

// Exercise the production bundle without opening a native window or launching FFmpeg.
test("import, render progress in place, reopen task and remove inputs", async (t) => {
  const html = readFileSync("dist/index.html", "utf8");
  const { window } = new JSDOM(html, { url: "http://localhost", pretendToBeVisual: true });
  t.after(() => window.close());
  globalThis.window = window;
  for (const key of ["document", "localStorage", "MutationObserver", "requestAnimationFrame"]) {
    globalThis[key] = window[key];
  }
  const find = selector => document.querySelector(selector);
  const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
  const videos = Array.from({ length: 7 }, (_, i) => "D:/素材/视频-" + i + ".mp4");
  const batches = [];
  const requests = [];
  const openedUrls = [];
  function edit(selector, value, type = "input") {
    const el = find(selector);
    el.value = value;
    el.dispatchEvent(new window.Event(type, { bubbles: true }));
  }
  // jsdom does not implement native dialog presentation.
  window.HTMLDialogElement.prototype.showModal ??= function () { this.open = true; };
  window.HTMLDialogElement.prototype.close ??= function () { this.open = false; };
  let complete;
  let probes = 0;
  let supported = ["h264_nvenc", "libx264"];
  mockWindows("main");
  mockIPC(async (cmd, args) => {
    switch (cmd) {
      case "system_overview": return { cpu: "Test CPU", integrated: [], discrete: ["Test GPU"], unknown: [], detected: true };
      case "probe_encoder":
        probes++;
        if (!supported) throw new Error("probe failed");
        return supported;
      case "get_disk_free_space": return 100_000_000_000;
      case "plugin:opener|open_url": return openedUrls.push(args.url);
      case "plugin:dialog|open": return ["D:/素材"];
      case "collect_input_videos": return { videos, warnings: ["<b>跳过</b>"] };
      case "generate_thumbnails":
        batches.push(args.request.videos.length);
        if (batches.length === 1) throw new Error("preview failed");
        return args.request.videos.map(video => ({ video, thumbnail: "data:image/jpeg;base64,YQ==" }));
      case "run_fission":
      case "run_pipeline":
        requests.push(args.request);
        return new Promise(resolve => { complete = resolve; });
    }
  }, { shouldMockEvents: true });
  localStorage.setItem("outputRoot", "D:/output");
  await import("../dist" + find("script[type=module]").getAttribute("src"));
  await frame();
  assert.equal(find(".mode-btn.active").dataset.mode, "split");
  assert.equal(find("[data-run]").textContent.trim(), "开始切片");
  find("[data-common]").click();
  assert.ok(find("#common").open);
  find("[data-credits]").click();
  assert.ok(find("#credits").open);
  assert.match(find("#credits").textContent, /PySceneDetect/);
  const table = find("#credits table");
  assert.deepEqual(Array.from(table.rows[0].cells, cell => cell.textContent), ["名称", "版本", "作用", "开源协议"]);
  assert.equal(table.rows.length, 6);
  for (const row of Array.from(table.rows).slice(1)) {
    assert.equal(row.cells.length, 4);
    assert.match(row.cells[1].textContent, /^\d+\./);
    assert.ok(row.cells[3].querySelector("[data-homepage]"));
  }
  assert.doesNotMatch(find("#credits").textContent, /源码许可|TypeScript|Rust|Vite|Python/);
  assert.deepEqual(openedUrls, []);
  const { permissions } = JSON.parse(readFileSync("src-tauri/capabilities/default.json", "utf8"));
  const allowed = permissions.find(p => p.identifier === "opener:allow-open-url").allow;
  const sites = Array.from(document.querySelectorAll("[data-homepage]"), b => b.dataset.homepage);
  assert.ok(sites.every(url => allowed.some(entry => entry.url === url)));
  assert.match(table.rows[2].cells[3].querySelector("button").dataset.homepage, /COPYING.GPLv3$/);
  find("#credits [data-homepage]").click();
  assert.deepEqual(openedUrls, ["https://www.scenedetect.com/"]);
  table.rows[1].cells[3].querySelector("button").click();
  assert.equal(openedUrls.at(-1), "https://github.com/Breakthrough/PySceneDetect/blob/v" + table.rows[1].cells[1].textContent + "/LICENSE");
  find("[data-close-credits]").click();
  assert.equal(find("#credits").open, false);
  assert.equal(find(".about-row h3").textContent, "混剪工具箱 " + JSON.parse(readFileSync("package.json", "utf8")).version);
  find(".about-row [data-homepage]").click();
  assert.equal(openedUrls.at(-1), "https://github.com/kinaschen/open-autoediting");
  assert.ok(find("#common").open);
  assert.ok(find("#encoder").disabled);
  assert.ok(find("[data-probe]").disabled);
  await frame();
  assert.doesNotMatch(find(".drawer-body").textContent, /输出设置|缓存|三个模式共用/);
  assert.equal(find(".hardware").hidden, false);
  assert.equal(find("[data-system=integrated]").textContent, "未检测到");
  assert.equal(find("[data-system=discrete]").textContent, "Test GPU");
  assert.match(find("[data-system=auto]").textContent, /NVENC/);
  const options = () => Array.from(find("#encoder").options, option => option.value);
  assert.deepEqual(options(), ["auto", "h264_nvenc", "libx264"]);
  assert.equal(find("#encoder").disabled, false);
  edit("#encoder", "h264_nvenc", "change");
  find("[data-close]").click();
  find("[data-common]").click();
  await frame();
  assert.equal(probes, 1);
  assert.equal(find("#encoder").value, "h264_nvenc");
  supported = ["libx264"];
  find("[data-probe]").click();
  await frame();
  assert.equal(probes, 2);
  assert.deepEqual(options(), ["auto", "libx264"]);
  assert.match(find("[data-system=auto]").textContent, /已恢复自动选择/);
  assert.equal(JSON.parse(localStorage.getItem("savedPipelineConfig")).encoder, "auto");
  edit("#encoder", "libx264", "change");
  supported = null;
  find("[data-probe]").click();
  await frame();
  assert.match(find("[data-system=auto]").textContent, /检测失败/);
  assert.equal(find("#encoder").value, "libx264");
  supported = ["h264_videotoolbox", "libx264"];
  find("[data-probe]").click();
  await frame();
  assert.deepEqual(options(), ["auto", "h264_videotoolbox", "libx264"]);
  assert.equal(find("#encoder").value, "libx264");
  find('[data-quality="balanced"]').click();
  find("[data-close]").click();
  assert.equal(find("#common").open, false);
  assert.match(find("#summary").textContent, /均衡/);
  assert.equal(find('[data-preset="智能推荐"]').getAttribute("aria-pressed"), "true");
  assert.equal(find(".advanced-split").open, false);
  assert.ok(find("#threshold").matches(":disabled"));
  find(".advanced-split").open = true;
  find("#manual-cuts").click();
  assert.equal(find("#threshold").matches(":disabled"), false);
  edit("#sensitivity", "72");
  assert.equal(find("#threshold").value, "28");
  find('[data-option="mergeShorterThan"]').click();
  assert.equal(find("#mergeShorterThan").value, "1.2");
  find('[data-option="boundaryDedupeFrames"]').click();
  assert.equal(find("#boundaryDedupeFrames").value, "3");
  find('[data-preset="粗略"]').click();
  assert.equal(find("#minSceneLen").value, "2");
  assert.equal(find("#mergeShorterThan").value, "0");
  assert.equal(find("#boundaryDedupeFrames").value, "0");
  find('[data-preset="精细"]').click();
  edit("#threshold", "43");
  assert.match(find("#summary").textContent, /自定义/);
  find(".empty-drop").click();
  await frame();
  assert.deepEqual(batches, [4, 3]);
  assert.equal(document.querySelectorAll(".thumb").length, 3);
  assert.equal(find(".import-warnings b"), null);
  find("[data-pick-video-folder]").click();
  await frame();
  assert.equal(document.querySelectorAll(".video-item").length, videos.length);
  assert.match(find(".import-status").textContent, /已在/);
  find('[data-mode="mix"]').click();
  assert.equal(document.querySelectorAll(".video-item").length, videos.length);
  assert.equal(find(".mode-btn.active").dataset.mode, "mix");
  assert.equal(find("#threshold").value, "43");
  assert.equal(find("#mixCount").value, "16");
  assert.equal(find(".mix-advanced").open, false);
  edit("#mixCount", "6");
  assert.match(find("#summary").textContent, /生成 6 条/);
  find('[data-mix-mode="manual"]').click();
  edit("#strategy1Count", "12");
  assert.match(find("#summary").textContent, /生成 20 条/);
  find("[data-reset]").click();
  assert.equal(find("#mixCount").value, "16");
  find('[data-mix-mode="manual"]').click();
  assert.equal(find("#strategy1Count").value, "8");
  assert.equal(find("#threshold").value, "43");
  assert.equal(find("#encoder").value, "libx264");
  assert.equal(find('[data-key="outputRoot"]').value, "D:/output");
  assert.equal(document.querySelectorAll(".video-item").length, videos.length);
  edit("#minDuration", "38");
  assert.ok(find("[data-run]").disabled);
  assert.match(find("#validation").textContent, /最长成片/);
  edit("#minDuration", "16");
  edit("#maxSourceRatio", "80");
  find("#strategy2Enabled").click();
  assert.match(find("#summary").textContent, /生成 8 条/);
  find("#strategy1Enabled").click();
  assert.ok(find("[data-run]").disabled);
  find("#strategy1Enabled").click();
  find("#strategy2Enabled").click();
  assert.equal(JSON.parse(localStorage.getItem("savedPipelineConfig")).maxSourceRatio, 0.8);
  edit("#file-prefix", "品牌");
  find("[data-run]").click();
  await frame();
  assert.deepEqual(requests[0].export, { filePrefix: "品牌", developerMode: false });
  assert.equal(requests[0].maxSourceRatio, 0.8);
  assert.equal(requests[0].threshold, 43);
  assert.equal(requests[0].smartSplit, false);
  assert.equal(requests[0].encoder, "libx264");
  await emit("pipeline-log", { stream: "stdout", line: "warning: 已跳过素材《坏文件.mp4》" });
  await emit("pipeline-log", { stream: "stdout", line: "warning: 空间可能不足，输出盘可用 0.01 GB" });
  await frame();
  assert.match(find("[data-live-progress]").textContent, /已跳过 1 个/);
  assert.match(find("[data-live-progress]").textContent, /空间可能不足/);
  const list = find(".video-list");
  await emit("pipeline-log", { stream: "stdout", line: "mix_progress: 1/2 80" });
  await frame();
  assert.equal(find("[role=progressbar]").getAttribute("aria-valuenow"), "40");
  assert.equal(find(".video-list"), list);
  find("[data-close-process-modal]").click();
  assert.equal(find(".modal-box"), null);
  find("[data-reopen-process-modal]").click();
  assert.ok(find("#live-log"));
  complete({ exitCode: 0, requestedMixes: 2, generatedMixes: 2, mixesDir: "D:/output" });
  await frame();
  find("[data-close-process-modal]").click();
  for (const [stderr, cancelled, title] of [
    ["No space left on device", false, "磁盘空间不足"],
    ["FFmpeg 连续 300 秒无渲染进度", false, "视频处理超时"],
    ["Permission denied", false, "无法访问文件或目录"],
    ["混剪参数与当前素材不匹配", false, "素材与混剪策略条件不匹配"],
    ["No space left on device", true, undefined],
  ]) {
    find("[data-run]").click();
    await frame();
    await emit("pipeline-log", { stream: "stdout", line: "策略 1 已启动" });
    complete({ exitCode: 1, stderr, cancelled });
    await frame();
    assert.equal(find(".alert-title")?.textContent, title);
    find("[data-close-process-modal]").click();
  }
  find("[data-clear-videos]").click();
  assert.ok(find(".empty-drop"));
  assert.ok(find("[data-run]").disabled);

  find('[data-mode="fission"]').click();
  for (const input of document.querySelectorAll("[data-fission-key]")) {
    input.value = "D:/" + input.dataset.fissionKey;
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
  }
  assert.equal(find("[data-run]").disabled, false);
  find("[data-run]").click();
  await frame();
  assert.equal(requests.at(-1).quality, "balanced");
  assert.equal(requests.at(-1).encoder, "libx264");
  await emit("pipeline-log", { stream: "stdout", line: "fission_progress: 1/1 75" });
  await frame();
  assert.equal(find("[role=progressbar]").getAttribute("aria-valuenow"), "75");
  complete({ exitCode: 0, generated: 1, requested: 1, outputDir: "D:/export" });
  await frame();
  assert.equal(find("[data-open-path]").dataset.openPath, "D:/export");
  find("[data-close-process-modal]").click();
  find('[data-mode="split"]').click();
  find("[data-common]").click();
  find("[data-reset-common]").click();
  assert.equal(find("#encoder").value, "auto");
  await frame();
  assert.equal(find("#encoder").value, "auto");
  supported = [];
  find("[data-probe]").click();
  await frame();
  assert.ok(find("#encoder").disabled);
  assert.deepEqual(options(), ["auto"]);
  assert.match(find("[data-system=auto]").textContent, /没有编码器通过检测/);
  find("[data-close]").click();
  assert.equal(find("#threshold").value, "43");
  find("[data-reset]").click();
  assert.equal(find("#threshold").value, "40");
  assert.equal(JSON.parse(localStorage.getItem("savedPipelineConfig")).smartSplit, true);
  find('[data-mode="mix"]').click();
  assert.equal(find("#maxSourceRatio").value, "80");
});
