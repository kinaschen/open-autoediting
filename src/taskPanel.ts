import { store } from "./state";
import { escapeHtml } from "./html";
import type { PipelineResult } from "./types";

function taskIssue() {
  const result = store.mode === "fission" ? store.lastFissionResult : store.lastResult;
  if (store.running || !result || result.cancelled || result.exitCode === 0) return;
  const details = [result.stderr, result.stdout, ...store.liveLogLines.slice(-60)].join("\n");
  const rules = [
    [/处理超时|无渲染进度|timed out/i, "视频处理超时", "请检查素材和磁盘是否能正常读取，或在通用设置中切换到 CPU 软件编码。"],
    [/no space left|disk (?:full|quota exceeded)|not enough space on the disk|(?:errno 28|winerror 112|os error 112)\b|磁盘空间不足/i,
      "磁盘空间不足", "请清理输出盘空间，或改用空间充足的输出目录后重试。"],
    [/permission denied|access is denied|read-only file system|拒绝访问|无法在输出目录创建临时文件夹/i,
      "无法访问文件或目录", "请检查素材的读取权限和输出目录的写入权限，关闭占用文件的程序后重试。"],
    [/no such file or directory|file not found|找不到指定|文件不存在/i,
      "找不到所需文件", "请根据日志核对路径，确认素材未移动、移动硬盘仍已连接。"],
    [/moov atom not found|invalid data found when processing input|error while decoding/i,
      "无法读取视频内容", "请检查日志中的素材能否正常播放，重新导出或移除损坏的素材后重试。"],
    [/no capable devices|cannot load (?:nvcuda|libcuda)|unknown encoder|error while opening encoder|unsupported device|编码器不可用/i,
      "编码器启动失败", "请在通用设置中选择 CPU 软件编码后重试，并检查显卡驱动。"],
  ] as const;
  for (const [pattern, title, tip] of rules) {
    if (pattern.test(details)) return { title, tip, strategy: false };
  }
  if (store.mode === "mix" && /没有找到可用混剪方案|过滤后只剩|混剪参数与当前素材不匹配|按当前片段数量组合后，时长无法落在|无法在指定时长/.test(details)) {
    return { title: "素材与混剪策略条件不匹配", tip: "请根据日志调整成片时长、片段数或来源限制，或导入更多素材。", strategy: true };
  }
}

function strategySummary(result: PipelineResult) {
  if (result.requestedMixes && !result.strategy1Requested && !result.strategy2Requested) {
    return `共 ${result.generatedMixes}/${result.requestedMixes} 条 · 固定首尾 ${result.strategy1Generated} · 固定开头 ${result.strategy2Generated}`;
  }
  const items: string[] = [];
  if (result.strategy1Requested > 0) {
    items.push(`固定首尾 ${result.strategy1Generated}/${result.strategy1Requested}`);
  }
  if (result.strategy2Requested > 0) {
    items.push(`固定开头 ${result.strategy2Generated}/${result.strategy2Requested}`);
  }
  return items.join(" · ");
}

function displayLogLine(line: string): string {
  // eslint-disable-next-line no-control-regex -- strip control bytes from process logs
  line = line.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "");
  if (line === "Traceback (most recent call last):") return "处理异常详情：";
  const mappings: Array<[string, string]> = [
    ["batch: ", "批次目录："],
    ["shots: ", "切片目录："],
    ["mixes: ", "混剪目录："],
    ["shot_dir: ", "单个视频切片目录："],
    ["mix_requested: ", "计划生成（条）："],
    ["mix_generated: ", "实际生成（条）："],
    ["strategy1_requested: ", "固定首尾计划（条）："],
    ["strategy1_generated: ", "固定首尾实际（条）："],
    ["strategy2_requested: ", "固定开头计划（条）："],
    ["strategy2_generated: ", "固定开头实际（条）："],
    ["warning: ", "提醒："],
    ["error: ", "错误："],
  ];
  for (const [prefix, label] of mappings) {
    if (line.startsWith(prefix)) return `${label}${line.slice(prefix.length)}`;
  }
  return line;
}

function colorLog(line: string): string {
  const displayLine = displayLogLine(line);
  if (/^(错误|error|traceback|exception)/i.test(displayLine) || displayLine.includes("Error:"))
    return `<span class="log-err">${escapeHtml(displayLine)}</span>`;
  if (/^(提醒|warning):/i.test(displayLine)) return `<span class="log-warn">${escapeHtml(displayLine)}</span>`;
  return `<span class="log-info">${escapeHtml(displayLine)}</span>`;
}

function liveLogContent() {
  if (store.liveLogLines.length === 0) return "等待处理日志…";
  return store.liveLogLines.slice(-160).map(colorLog).join("\n");
}

function renderMixProgress() {
  const notice = store.skippedInputs ? `<div class="task-note">已跳过 ${store.skippedInputs} 个无法读取的素材，详见日志。</div>` : "";
  if (!store.running) return notice;
  const notes = notice + (store.spaceWarning ? `<div class="task-note">${escapeHtml(store.spaceWarning)}</div>` : "");
  const isFission = store.mode === "fission";
  const total = isFission ? store.fissionProgressTotal : store.mixProgressTotal;
  if (total <= 0) return notes;
  const progress = isFission ? store.fissionProgress : store.mixProgress;
  let sum = 0;
  for (const value of progress.values()) sum += value;
  const percent = sum >= total * 100 ? 100 : Math.min(99, Math.round(sum / total));
  const elapsed = (Date.now() - store.renderStarted) / 1000;
  const remaining = Math.ceil(elapsed * (total * 100 - sum) / sum);
  const eta = elapsed >= 5 && percent >= 2 && percent < 100 && remaining > 0
    ? ` · 约剩 ${remaining >= 60 ? Math.ceil(remaining / 60) + " 分钟" : remaining + " 秒"}`
    : "";
  return notes + `
    <div class="mix-progress" id="mix-progress" role="progressbar" aria-label="渲染进度" aria-valuenow="${percent}">
      <div class="mix-progress-label"><span>${isFission ? "裂变渲染进度" : "混剪渲染进度"}${eta}</span><strong>${percent}%</strong></div>
      <div class="mix-progress-track"><span style="width:${percent}%"></span></div>
    </div>
  `;
}

export function renderProcessModal() {
  if (!store.showProcessModal) return "";
  const isSplit = store.mode === "split";
  const isFission = store.mode === "fission";
  const ok = store.lastResult?.exitCode === 0;
  const partial = !isSplit
    && ok
    && (store.lastResult?.requestedMixes ?? 0) > 0
    && (store.lastResult?.generatedMixes ?? 0) < (store.lastResult?.requestedMixes ?? 0);

  const issue = taskIssue();
  const isStrategyMismatch = issue?.strategy;

  const headerLeft = store.running
    ? `<span>${store.cancelling ? "正在取消任务…" : isSplit ? "正在切片镜头…" : "正在生成混剪…"}</span>`
    : store.lastResult?.cancelled
      ? "<span>任务已取消</span>"
      : ok
        ? `<span>${partial ? "混剪部分完成" : isSplit ? "切点与切片导出完成" : "混剪视频生成完成"}</span>`
        : isStrategyMismatch
          ? `<span style="color: #b45309;">⚠️ 策略条件未匹配（配置提示）</span>`
          : "<span>处理失败</span>";

  const fissionOk = store.lastFissionResult?.exitCode === 0;
  const currentOk = isFission ? fissionOk : ok;
  const openPath = isFission ? store.lastFissionResult?.outputDir : isSplit ? store.lastResult?.shotsDir : store.lastResult?.mixesDir;

  return `
    <div class="modal-overlay" ${!store.running ? 'data-modal-bg=""' : ""}>
      <div class="modal-box" role="dialog" aria-modal="true" aria-label="任务详情">
        <div class="modal-header">
          ${isFission ? (store.running ? "<span>正在生成裂变视频…</span>" : store.lastFissionResult?.cancelled ? "<span>任务已取消</span>" : currentOk ? "<span>裂变视频生成完成</span>" : "<span>处理失败</span>") : headerLeft}
          ${!store.running ? `<button type="button" class="icon-btn ghost" data-close-process-modal>✕</button>` : ""}
        </div>
        <div data-live-progress>${renderMixProgress()}</div>
        ${issue ? `
          <div class="strategy-alert-banner" role="alert">
            <div class="alert-content">
              <div class="alert-title">${escapeHtml(issue.title)}</div>
              <div class="alert-tip">${escapeHtml(issue.tip)}</div>
            </div>
          </div>
        ` : ""}
        <pre class="log-block modal-log" ${store.running ? 'id="live-log"' : ""}>${liveLogContent()}</pre>
        <div class="modal-footer">
          <button type="button" data-copy-log>复制日志</button>
          ${store.running ? `<button type="button" class="ghost danger" data-cancel-pipeline ${store.cancelling ? "disabled" : ""}>${store.cancelling ? "取消中…" : "取消任务"}</button>` : ""}
          ${currentOk && openPath ? `<button type="button" data-open-path="${escapeHtml(openPath)}">打开文件夹</button>` : ""}
          <button type="button" class="ghost" data-close-process-modal>${store.running ? "后台运行" : "关闭"}</button>
        </div>
      </div>
    </div>
  `;
}

export function renderResult() {
  const skipped = store.skippedInputs ? ` · 跳过 ${store.skippedInputs} 个素材` : "";
  if (store.mode === "fission") {
    if (store.running || store.showProcessModal || !store.lastFissionResult) return "";
    const result = store.lastFissionResult;
    const ok = result.exitCode === 0;
    return `<div class="result-panel ${result.cancelled ? "warning" : ok ? "ok" : "error"}"><div class="result-row"><span class="status-dot ${result.cancelled ? "warn" : ok ? "ok" : "error"}"></span><strong>${result.cancelled ? "任务已取消" : ok ? `裂变完成（${result.generated}/${result.requested} 条）` : "裂变失败"}${skipped}</strong><button type="button" class="ghost" data-reopen-process-modal>查看详情</button>${ok && result.outputDir ? `<button type="button" data-open-path="${escapeHtml(result.outputDir)}" class="ml-auto">打开文件夹</button>` : ""}</div></div>`;
  }
  if (store.running || store.showProcessModal || !store.lastResult) return "";
  const ok = store.lastResult.exitCode === 0;
  const isSplit = store.mode === "split";
  const partial = !isSplit
    && ok
    && store.lastResult.requestedMixes > 0
    && store.lastResult.generatedMixes < store.lastResult.requestedMixes;
  const completionLabel = partial
    ? `部分完成（${strategySummary(store.lastResult)}）`
    : isSplit ? "切片完成" : strategySummary(store.lastResult)
      ? `混剪完成（${strategySummary(store.lastResult)}）`
      : "混剪完成";
  const openPath = isSplit ? store.lastResult.shotsDir : store.lastResult.mixesDir;
  const cancelled = store.lastResult.cancelled;
  const isStrategyMismatch = taskIssue()?.strategy;

  return `
    <div class="result-panel ${cancelled || isStrategyMismatch ? "warning" : ok ? (partial ? "warning" : "ok") : "error"}">
      <div class="result-row">
        <span class="status-dot ${cancelled || isStrategyMismatch ? "warn" : ok ? (partial ? "warn" : "ok") : "error"}"></span>
        <strong>${cancelled ? "任务已取消" : isStrategyMismatch ? "⚠️ 策略条件未匹配（请调整配置）" : ok ? completionLabel : "处理失败"}${skipped}</strong>
        <button type="button" class="ghost" data-reopen-process-modal>查看详情</button>
        ${ok && openPath ? `<button type="button" data-open-path="${escapeHtml(openPath)}" class="ml-auto">打开文件夹</button>` : ""}
      </div>
    </div>
  `;
}


// Coalesce bursts of engine output without rebuilding the form or the video list.
let scheduled = false;
export function scheduleTaskUpdate() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    const log = document.querySelector("#live-log");
    if (!log) return;
    const progress = document.querySelector("[data-live-progress]");
    if (progress) progress.innerHTML = renderMixProgress();
    const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
    log.innerHTML = liveLogContent();
    if (follow) log.scrollTop = log.scrollHeight;
  });
}
