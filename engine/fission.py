#!/usr/bin/env python3
"""Generate every opening/middle/ending MP4 combination on a 9:16 or 16:9 canvas."""

import argparse
import csv
import hashlib
import itertools
import json
import math
import re
import sys
from pathlib import Path

from delivery import check_space
from video_tools import concat_clips_normalized, inspect_inputs, probe_duration


def log(message):
    print(message, flush=True)


def mp4_files(directory):
    path = Path(directory).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"目录不存在或不是文件夹：{path}")
    return sorted((item for item in path.iterdir() if item.is_file() and item.suffix.lower() == ".mp4"), key=lambda p: p.name.lower())


def safe_name(value):
    value = re.sub(r"[^\w\-\u4e00-\u9fff.]+", "_", value, flags=re.UNICODE).strip("._")
    return value or "clip"


def truncate_utf8(value, max_bytes):
    """按 UTF-8 字节安全截断，避免超过文件系统单文件名长度限制。"""
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip("._")


def canvas_size(short_side, aspect_ratio):
    """短边是 720 或 1080。9:16 时短边为宽，16:9 时短边为高。"""
    if short_side not in (720, 1080):
        raise ValueError("输出短边只能是 720 或 1080。")
    if aspect_ratio not in ("9:16", "16:9"):
        raise ValueError("宽高比只能是 9:16 或 16:9。")
    long_side = short_side * 16 // 9
    if aspect_ratio == "16:9":
        return long_side, short_side
    return short_side, long_side


def output_name(opening, middles, ending, used):
    sources = [opening, *middles, ending]
    digest = hashlib.sha1("\0".join(str(item.resolve()) for item in sources).encode("utf-8")).hexdigest()[:8]
    names = "__".join(safe_name(item.stem) for item in sources)
    # APFS 单个文件名通常最多 255 字节，为扩展名、哈希和必要分隔符预留空间。
    base = truncate_utf8(f"裂变_{names}", 220)
    candidate = f"{base}_{digest}.mp4"
    if candidate in used:
        candidate = f"{base}_{digest}_{len(used) + 1}.mp4"
    used.add(candidate)
    return candidate


def run(args):
    from delivery import Delivery, work_area
    from video_tools import resolve_encoder

    delivery = Delivery(Path(args.output_dir), args)
    log(f"编码器：{resolve_encoder(args.encoder)}")
    with work_area(args) as work:
        staging = Path(work)
        render_fission(args, staging)
        delivery.results(staging, fission=True)
    log(f"裂变输出目录：{delivery.root}")


def render_fission(args, output):
    openings = mp4_files(args.opening_dir)
    middles = mp4_files(args.middle_dir)
    endings = mp4_files(args.ending_dir)
    if not openings:
        raise ValueError("开头片段目录中没有 MP4 文件。")
    if not middles:
        raise ValueError("中间片段目录中没有 MP4 文件。")
    if not endings:
        raise ValueError("结尾片段目录中没有 MP4 文件。")
    info = inspect_inputs(list(dict.fromkeys(openings + middles + endings)))
    openings = [path for path in openings if path in info]
    middles = [path for path in middles if path in info]
    endings = [path for path in endings if path in info]
    if not openings or not endings:
        raise ValueError("跳过损坏素材后，开头或结尾目录没有可用视频。")
    if args.middle_count <= 0:
        raise ValueError("中间片段数必须大于 0。")
    if args.middle_count > len(middles):
        raise ValueError(f"中间片段数为 {args.middle_count}，但中间片段目录只有 {len(middles)} 个 MP4 文件。")
    if args.max_videos <= 0:
        raise ValueError("最多生成视频数必须大于 0。")
    width, height = canvas_size(args.target_width, args.aspect_ratio)

    output.mkdir(parents=True, exist_ok=True)
    valid_edges = (
        (opening, ending)
        for opening in openings
        for ending in endings
        if opening != ending
    )
    middle_combinations = math.comb(len(middles), args.middle_count)
    total_jobs = (len(openings) * len(endings) - len(set(openings) & set(endings))) * middle_combinations
    job_iter = (
        (opening, list(selected_middles), ending)
        for opening, ending in valid_edges
        for selected_middles in itertools.combinations(middles, args.middle_count)
    )
    jobs = list(itertools.islice(job_iter, args.max_videos))
    log(f"fission_requested: {len(jobs)}")
    log(f"裂变画布：{width}×{height}（{args.aspect_ratio}）")
    log(
        f"裂变组合：{len(openings)} 个开头 × "
        f"C({len(middles)},{args.middle_count})={middle_combinations} 组中间片段 × "
        f"{len(endings)} 个结尾，可生成 {total_jobs} 条，本次生成 {len(jobs)} 条"
    )
    if not jobs:
        raise ValueError("没有可生成的组合（开头和结尾不能是同一个文件）。")

    seconds = sum(info[path][0] for first, middle, last in jobs for path in (first, *middle, last))
    check_space(output, 0, seconds, args.quality)
    manifest = []
    used = set()
    staging = output / ".fission-staging"
    staging.mkdir(exist_ok=True)
    try:
        for index, (opening, selected_middles, ending) in enumerate(jobs, start=1):
            name = output_name(opening, selected_middles, ending, used)
            final_path = output / name
            staged_path = staging / name
            log(f"正在生成裂变视频：{index}/{len(jobs)}《{opening.name}》+ {len(selected_middles)} 个中间片段 +《{ending.name}》")
            concat_clips_normalized(
                [opening, *selected_middles, ending], staged_path, staging / f"{index:05d}.txt",
                width, height,
                encoder=args.encoder, quality=args.quality,
                progress_callback=lambda percent, i=index: log(f"fission_progress: {i}/{len(jobs)} {round(percent)}"),
            )
            staged_path.replace(final_path)
            manifest.append({
                "file": str(final_path), "opening": str(opening),
                "middle": " | ".join(str(item) for item in selected_middles), "ending": str(ending),
                "duration": round(probe_duration(final_path), 3),
                "width": width, "height": height,
            })
    finally:
        for item in staging.glob("*"):
            item.unlink(missing_ok=True)
        staging.rmdir()

    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "manifest.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["file", "opening", "middle", "ending", "duration", "width", "height"])
        writer.writeheader()
        writer.writerows(manifest)
    log(f"fission_generated: {len(manifest)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate opening/ending fission videos.")
    parser.add_argument("--opening-dir", required=True)
    parser.add_argument("--middle-dir", required=True)
    parser.add_argument("--ending-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--target-width", type=int, choices=[720, 1080], default=1080)
    parser.add_argument("--aspect-ratio", choices=["9:16", "16:9"], default="9:16")
    parser.add_argument("--encoder", choices=["auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"], default="auto")
    parser.add_argument("--quality", choices=["fast", "balanced", "quality"], default="balanced")
    parser.add_argument("--middle-count", type=int, default=3)
    parser.add_argument("--max-videos", type=int, default=50)
    from delivery import add_output_options
    add_output_options(parser)
    args = parser.parse_args(argv)
    log("视频裂变引擎已就绪")
    run(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        log(f"error: {error}")
        sys.exit(1)
