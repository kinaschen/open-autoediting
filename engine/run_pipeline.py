#!/usr/bin/env python3
"""批量切片和混剪的一键流水线入口。

这里故意用子进程调用各个小脚本，而不是把逻辑都复制进来。
这样单独切片、单独混剪这些命令仍然可用，同时也有一个完整流程入口。
"""

import argparse
import json
import math
import sys
from pathlib import Path

from delivery import Delivery, add_output_options, check_space, work_area
from pipeline_config import merge_args_with_config
from video_tools import inspect_inputs, resolve_encoder, write_json


def log(message):
    print(message, flush=True)


def video_files(input_dir):
    return sorted(path for path in input_dir.glob("*.mp4") if path.is_file())


def selected_video_files(args):
    if getattr(args, "input_files", None):
        videos = [path.expanduser().resolve() for path in args.input_files]
        missing = [path for path in videos if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"输入视频不存在：{missing[0]}")
        return videos
    return video_files(args.input_dir.expanduser().resolve())


def split_videos(videos, shots_dir, args):
    """对每个输入 MP4 跑 PySceneDetect，并返回对应的切片目录。"""
    import concurrent.futures

    log("正在加载切片引擎")
    from shot_split_pyscenedetect import split_video_from_args
    from video_tools import recommended_worker_count

    total = len(videos)
    workers = recommended_worker_count(args.encoder, args.quality, total)
    log(f"开始切片：共 {total} 个视频，并行度 {workers}")

    def split_one(item):
        index, video = item
        out = shots_dir / f"source_{index:04d}"
        log(f"正在切片：第 {index}/{total} 个视频《{video.name}》")
        split_video_from_args(
            argparse.Namespace(
                input=video,
                video_info=videos[video],
                output=out,
                detector="content",
                smart_split=getattr(args, "smart_split", False),
                threshold=args.threshold,
                adaptive_threshold=4.0,
                min_scene_len=args.min_scene_len,
                accurate=True,
                no_split=False,
                no_keyframes=True,
                boundary_dedupe_frames=args.boundary_dedupe_frames,
                merge_shorter_than=args.merge_shorter_than,
                encoder=args.encoder,
                quality=args.quality,
            )
        )
        write_json(out / "source_meta.json", {"name": video.stem, "path": str(video)})
        log(f"切片完成：第 {index}/{total} 个视频《{video.name}》")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        outputs = list(executor.map(split_one, enumerate(videos, start=1)))
    log("切片阶段完成")
    return outputs



def make_mixes(shot_dirs, mixes_dir, args):
    """基于所有切片子目录生成最终混剪视频。"""
    from mix_shots import mix_from_args

    log("开始混剪")
    log("正在生成混剪方案")
    mix_from_args(
        argparse.Namespace(
            sources=list(shot_dirs),
            output=mixes_dir,
            auto_mix_count=getattr(args, "auto_mix_count", 0),
            per_strategy=args.per_strategy,
            strategy1_enabled=args.strategy1_enabled,
            strategy2_enabled=args.strategy2_enabled,
            strategy1_count=args.strategy1_count if args.strategy1_count is not None else args.per_strategy,
            strategy2_count=args.strategy2_count if args.strategy2_count is not None else args.per_strategy,
            middle_count=args.middle_count,
            body_count=args.body_count,
            min_duration=args.min_duration,
            max_duration=args.max_duration,
            min_clip_duration=args.min_clip_duration,
            drop_last_shorter_than=args.min_clip_duration,
            min_sources=args.min_sources,
            max_source_ratio=args.max_source_ratio,
            max_attempts=100,
            encoder=args.encoder,
            quality=args.quality,
            seed=args.seed,
        )
    )
    log("混剪阶段完成")


def validate_args(args, videos):
    finite_fields = {
        "threshold": args.threshold,
        "min_scene_len": args.min_scene_len,
        "merge_shorter_than": args.merge_shorter_than,
        "min_duration": args.min_duration,
        "max_duration": args.max_duration,
        "min_clip_duration": args.min_clip_duration,
        "max_source_ratio": args.max_source_ratio,
    }
    for name, value in finite_fields.items():
        if not math.isfinite(value):
            raise ValueError(f"参数 {name} 必须是有限数字。")

    if args.threshold <= 0:
        raise ValueError("切片阈值必须大于 0。")
    if args.min_scene_len <= 0:
        raise ValueError("最短镜头时长必须大于 0。")
    if args.merge_shorter_than < 0:
        raise ValueError("短片段合并阈值不能为负数。")
    if args.boundary_dedupe_frames < 0:
        raise ValueError("边界去重帧数不能为负数。")
    if not args.split_only:
        if getattr(args, "auto_mix_count", 0) < 0:
            raise ValueError("智能混剪条数不能为负数。")
        if not getattr(args, "auto_mix_count", 0):
            if not args.strategy1_enabled and not args.strategy2_enabled:
                raise ValueError("请至少启用一种混剪策略。")
            strategy1_count = args.strategy1_count if args.strategy1_count is not None else args.per_strategy
            strategy2_count = args.strategy2_count if args.strategy2_count is not None else args.per_strategy
            if args.strategy1_enabled and strategy1_count <= 0:
                raise ValueError("固定首尾策略的生成条数必须大于 0。")
            if args.strategy2_enabled and strategy2_count <= 0:
                raise ValueError("固定开头策略的生成条数必须大于 0。")
            if args.strategy1_enabled and args.middle_count <= 0:
                raise ValueError("固定首尾策略的中间片段数必须大于 0。")
            if args.strategy2_enabled and args.body_count <= 0:
                raise ValueError("固定开头策略的主体片段数必须大于 0。")
        if args.min_duration <= 0 or args.max_duration <= 0:
            raise ValueError("最短和最长成片时长必须大于 0。")
        if args.min_duration > args.max_duration:
            raise ValueError("最短成片时长不能大于最长成片时长。")
        if args.min_clip_duration < 0:
            raise ValueError("素材最短时长不能为负数。")
        if args.min_sources <= 0:
            raise ValueError("最少来源数必须大于 0。")
        if args.min_sources > len(videos):
            raise ValueError(
                f"最少来源数设置为 {args.min_sources}，但只选择了 {len(videos)} 个输入视频。"
            )
        if not 0 < args.max_source_ratio <= 1:
            raise ValueError("单一来源最高占比必须大于 0 且不超过 1。")



def main():
    parser = argparse.ArgumentParser(description="Run shot splitting, mix generation, and preview creation.")
    parser.add_argument("--fission", action="store_true", help="Run opening/ending fission mode.")
    parser.add_argument("--opening-dir", type=Path)
    parser.add_argument("--middle-dir", type=Path)
    parser.add_argument("--ending-dir", type=Path)
    parser.add_argument("--fission-output-dir", type=Path)
    parser.add_argument("--target-width", type=int, choices=[720, 1080], default=1080)
    parser.add_argument("--aspect-ratio", choices=["9:16", "16:9"], default="9:16")
    parser.add_argument("--max-videos", type=int, default=50)
    parser.add_argument("--config", type=Path, help="Path to a flat YAML/JSON config file.")
    parser.add_argument("--input-dir", type=Path)
    parser.add_argument("--input", dest="input_files", nargs="+", type=Path, help="Specific MP4 files to remix.")
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--batch-name")
    parser.add_argument("--python")
    parser.add_argument("--smart-split", action="store_true", help="按每条视频的画面变化自动设置切点。")
    parser.add_argument("--threshold", type=float)
    parser.add_argument("--min-scene-len", type=float)
    parser.add_argument("--merge-shorter-than", type=float)
    parser.add_argument("--boundary-dedupe-frames", type=int)
    parser.add_argument("--auto-mix-count", type=int, default=0)
    parser.add_argument("--per-strategy", type=int)
    parser.add_argument("--strategy1-enabled", action=argparse.BooleanOptionalAction)
    parser.add_argument("--strategy2-enabled", action=argparse.BooleanOptionalAction)
    parser.add_argument("--strategy1-count", type=int)
    parser.add_argument("--strategy2-count", type=int)
    parser.add_argument("--middle-count", type=int)
    parser.add_argument("--body-count", type=int)
    parser.add_argument("--min-duration", type=float)
    parser.add_argument("--max-duration", type=float)
    parser.add_argument("--min-clip-duration", type=float)
    parser.add_argument("--min-sources", type=int)
    parser.add_argument("--max-source-ratio", type=float)
    parser.add_argument("--encoder", choices=["auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"])
    parser.add_argument("--quality", choices=["fast", "balanced", "quality"])
    parser.add_argument("--seed", type=int)
    parser.add_argument("--split-only", action="store_true", help="只切片，不混剪。")
    add_output_options(parser)
    parser.add_argument("--probe-encoders", action="store_true")
    parser.add_argument("--probe-encoder", action="store_true")
    parsed = parser.parse_args()
    if parsed.probe_encoders:
        from video_tools import available_encoders
        print(json.dumps(available_encoders()))
        return
    if parsed.probe_encoder:
        from video_tools import encoder_works
        selected = resolve_encoder("auto")
        print(selected if encoder_works(selected) else "unavailable")
        return
    if parsed.fission:
        from fission import run as run_fission
        if not parsed.opening_dir or not parsed.middle_dir or not parsed.ending_dir or not parsed.fission_output_dir:
            raise ValueError("裂变模式需要开头目录、中间目录、结尾目录和输出目录。")
        parsed.output_dir = parsed.fission_output_dir
        parsed.quality = parsed.quality or "balanced"
        parsed.encoder = parsed.encoder or "auto"
        parsed.middle_count = parsed.middle_count if parsed.middle_count is not None else 3
        run_fission(parsed)
        return
    args = merge_args_with_config(parsed)
    log("视频处理引擎已就绪")

    videos = selected_video_files(args)
    if not videos:
        raise ValueError("没有选择 MP4 视频文件。")
    videos = inspect_inputs(videos)
    validate_args(args, list(videos))

    batch_dir = args.output_root.expanduser().resolve()
    if args.batch_name:
        batch_dir /= args.batch_name
    delivery = Delivery(batch_dir, args)
    seconds = 0
    if not args.split_only:
        count = args.auto_mix_count or sum((getattr(args, f"strategy{i}_count") or args.per_strategy)
                    for i in (1, 2) if getattr(args, f"strategy{i}_enabled"))
        seconds = count * (args.min_duration + args.max_duration) / 2
    check_space(delivery.root, sum(path.stat().st_size for path in videos), seconds, args.quality)
    log(f"batch: {delivery.root}")
    log(f"已选择 {len(videos)} 个视频")
    log(f"输出质量：{args.quality}")
    log(f"编码器：{resolve_encoder(args.encoder)}")
    with work_area(args) as work:
        shot_dirs = split_videos(videos, Path(work), args)
        if args.split_only:
            log(f"shots: {delivery.root}")
            delivery.shots(videos, shot_dirs)
        else:
            mixes_dir = Path(work) / "mixes"
            mixes_dir.mkdir()
            make_mixes(shot_dirs, mixes_dir, args)
            delivery.results(mixes_dir)
            if args.keep_shots:
                delivery.shots(videos, shot_dirs, intermediate=True)
    log(f"输出目录：{delivery.root}")


if __name__ == "__main__":
    sys.exit(main())
