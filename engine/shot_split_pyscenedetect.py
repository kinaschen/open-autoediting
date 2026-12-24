#!/usr/bin/env python3
"""用 PySceneDetect 把单个 MP4 按镜头切成 clip。

脚本会输出一个可复用的切片目录：

clips/      切出来的镜头视频
keyframes/  每个镜头的一张代表帧
scenes.*    给 mix_shots.py 使用的时间码元数据
"""

import argparse
from pathlib import Path

from scenedetect import AdaptiveDetector, ContentDetector, SceneManager, open_video
from video_tools import (
    detect_boundary_overlap,
    extract_keyframe,
    probe_video_info,
    resolve_existing_path,
    scene_record,
    seconds_to_timecode,
    split_clip,
    write_scene_reports,
)


def log(message):
    print(message, flush=True)


def detect_scenes(input_path, detector, threshold, min_scene_len, adaptive_threshold):
    """返回一个输入视频的 PySceneDetect 镜头边界。"""
    video = open_video(str(input_path))
    scene_manager = SceneManager()
    min_len_frames = max(1, round(min_scene_len * video.frame_rate))

    if detector == "adaptive":
        # AdaptiveDetector 会把当前帧变化分数和附近帧对比。
        # 如果视频里有很多镜头运动，它通常会更稳一点。
        scene_manager.add_detector(
            AdaptiveDetector(
                adaptive_threshold=adaptive_threshold,
                min_scene_len=min_len_frames,
            )
        )
    else:
        # ContentDetector 是默认方案：简单、可预期，也容易用 --threshold 调参。
        # 阈值越高，切得越少。
        scene_manager.add_detector(
            ContentDetector(
                threshold=threshold,
                min_scene_len=min_len_frames,
            )
        )

    log(f"正在分析画面变化，查找镜头边界（文件：{input_path.name}）...")
    scene_manager.detect_scenes(video=video, show_progress=False)
    return scene_manager.get_scene_list()


def detect_scenes_with_fallback(input_path, detector, threshold, min_scene_len, adaptive_threshold, duration):
    scene_list = detect_scenes(input_path, detector, threshold, min_scene_len, adaptive_threshold)
    effective_detector = detector
    effective_threshold = threshold

    if scene_list or detector != "content" or duration < min_scene_len * 2:
        return scene_list, effective_detector, effective_threshold

    fallback_threshold = min(threshold, 30.0)
    if fallback_threshold < threshold:
        log(f"未检测到明显镜头边界，降低检测阈值到 {fallback_threshold:g} 重试")
        fallback_scene_list = detect_scenes(input_path, "content", fallback_threshold, min_scene_len, adaptive_threshold)
        if fallback_scene_list:
            return fallback_scene_list, "content", fallback_threshold

    log("降低阈值后仍未检测到明显镜头边界，改用自适应检测重试")
    fallback_scene_list = detect_scenes(input_path, "adaptive", threshold, min_scene_len, adaptive_threshold)
    if fallback_scene_list:
        return fallback_scene_list, "adaptive", adaptive_threshold

    return scene_list, effective_detector, effective_threshold


def build_scenes(scene_list, duration):
    """把 PySceneDetect 的帧时间转换成我们自己的 JSON/CSV 镜头结构。"""
    if not scene_list:
        scene_list = []

    scenes = []
    for index, (start_time, end_time) in enumerate(scene_list, start=1):
        start = max(0.0, start_time.get_seconds())
        end = min(duration, end_time.get_seconds())
        if end - start >= 0.05:
            scenes.append(scene_record(index, start, end))
    if not scenes:
        scenes.append(scene_record(1, 0.0, duration))
    return scenes


def merge_short_scenes(scenes, merge_shorter_than, log_merges=True):
    """把短片段并回前一个片段，减少动作/字幕/尾巴造成的误切。"""
    scenes = [dict(scene) for scene in scenes]
    if merge_shorter_than <= 0 or len(scenes) <= 2:
        return scenes, 0

    merged = [scenes[0]]
    merge_count = 0
    for scene in scenes[1:]:
        if scene["duration"] < merge_shorter_than:
            merged[-1]["end"] = scene["end"]
            refresh_scene(merged[-1])
            merge_count += 1
            if log_merges:
                log(f"合并过短片段：第 {scene['index']:03d} 个片段已并入前一个片段")
            continue
        merged.append(scene)

    for new_index, scene in enumerate(merged, start=1):
        scene["index"] = new_index
    return merged, merge_count


def oversegmented_merge_threshold(merged_scenes, merge_shorter_than, duration):
    """If a long video is cut into many tiny clips, merge short fragments more aggressively."""
    if merge_shorter_than >= 3.0 or len(merged_scenes) < 12:
        return merge_shorter_than

    average_duration = duration / len(merged_scenes)
    if average_duration >= 6.5:
        return merge_shorter_than

    fallback_merge_shorter_than = 3.0
    log(f"切片过碎，改为合并短于 {fallback_merge_shorter_than:g} 秒的片段")
    return fallback_merge_shorter_than


def refresh_scene(scene):
    scene["duration"] = round(scene["end"] - scene["start"], 3)
    scene["start_timecode"] = seconds_to_timecode(scene["start"])
    scene["end_timecode"] = seconds_to_timecode(scene["end"])


def export_scene(input_path, scene, clips_dir, keyframes_dir, accurate, no_split, no_keyframes, encoder, quality):
    name = f"shot_{scene['index']:03d}"
    if not no_split:
        clip_path = clips_dir / f"{name}.mp4"
        split_clip(input_path, clip_path, scene["start"], scene["end"], accurate, encoder, quality)
        scene["video"] = str(clip_path)
    else:
        scene["video"] = ""

    if not no_keyframes:
        keyframe_path = keyframes_dir / f"{name}.jpg"
        extract_keyframe(input_path, keyframe_path, scene["start"] + scene["duration"] / 2)
        scene["keyframe"] = str(keyframe_path)
    else:
        scene["keyframe"] = ""


def dedupe_boundaries(input_path, scenes, clips_dir, keyframes_dir, accurate, no_keyframes, frame_rate, max_frames, encoder, quality):
    """相邻 clip 头尾有重复帧时，把重复帧只保留在后一个 clip。"""
    if max_frames <= 0:
        return 0

    fixes = 0
    frame_duration = 1.0 / frame_rate
    for index in range(len(scenes) - 1):
        prev_scene = scenes[index]
        next_scene = scenes[index + 1]
        prev_clip = clips_dir / f"shot_{prev_scene['index']:03d}.mp4"
        next_clip = clips_dir / f"shot_{next_scene['index']:03d}.mp4"
        overlap = detect_boundary_overlap(prev_clip, next_clip, max_frames=max_frames)
        if overlap <= 0:
            continue

        trim_seconds = overlap * frame_duration
        new_end = round(prev_scene["end"] - trim_seconds, 6)
        if new_end <= prev_scene["start"] + frame_duration:
            continue

        prev_scene["end"] = new_end
        refresh_scene(prev_scene)
        export_scene(input_path, prev_scene, clips_dir, keyframes_dir, accurate, False, no_keyframes, encoder, quality)
        fixes += 1
        log(f"去除边界重复帧：第 {prev_scene['index']:03d} 个片段裁掉 {overlap} 帧")
    return fixes


def split_video_from_args(args):
    input_path = resolve_existing_path(args.input)

    output_dir = (args.output or input_path.with_suffix("")).expanduser().resolve()
    clips_dir = output_dir
    keyframes_dir = output_dir / "keyframes"
    output_dir.mkdir(parents=True, exist_ok=True)
    if not args.no_keyframes:
        keyframes_dir.mkdir(parents=True, exist_ok=True)

    log("正在读取视频信息")
    duration, frame_rate = getattr(args, "video_info", None) or probe_video_info(input_path)
    log(f"视频时长：{seconds_to_timecode(duration)}")
    log(f"视频帧率：{frame_rate:.2f}")
    scene_list, effective_detector, effective_threshold = detect_scenes_with_fallback(
        input_path,
        args.detector,
        args.threshold,
        args.min_scene_len,
        args.adaptive_threshold,
        duration,
    )
    log(f"镜头检测完成：发现 {len(scene_list)} 个原始镜头")
    original_scenes = build_scenes(scene_list, duration)
    preliminary_scenes, _ = merge_short_scenes(original_scenes, args.merge_shorter_than, log_merges=False)
    effective_merge_shorter_than = oversegmented_merge_threshold(
        preliminary_scenes,
        args.merge_shorter_than,
        duration,
    )
    scenes, merge_count = merge_short_scenes(original_scenes, effective_merge_shorter_than)
    log(f"准备导出 {len(scenes)} 个切片")

    for index, scene in enumerate(scenes, start=1):
        log(f"正在导出切片：{index}/{len(scenes)}")
        export_scene(input_path, scene, clips_dir, keyframes_dir, args.accurate, args.no_split, args.no_keyframes, args.encoder, args.quality)

    dedupe_count = 0
    if not args.no_split:
        log("正在检查切片边界，去除重复帧")
        dedupe_count = dedupe_boundaries(
            input_path,
            scenes,
            clips_dir,
            keyframes_dir,
            args.accurate,
            args.no_keyframes,
            frame_rate,
            args.boundary_dedupe_frames,
            args.encoder,
            args.quality,
        )

    write_scene_reports(output_dir, scenes)
    log(f"输入视频：{input_path}")
    log(f"切片目录：{output_dir}")
    log(f"最终切片数：{len(scenes)}")
    detector_labels = {"content": "内容变化检测", "adaptive": "自适应检测"}
    quality_labels = {"fast": "快速", "balanced": "均衡", "quality": "高质量"}
    encoder_label = "自动选择" if args.encoder == "auto" else args.encoder
    log(f"检测方式：{detector_labels.get(effective_detector, effective_detector)}")
    log(f"检测阈值：{effective_threshold}")
    log(f"最短镜头：{args.min_scene_len} 秒")
    log(f"短片段合并阈值：{effective_merge_shorter_than} 秒")
    log(f"合并过短片段：{merge_count} 个")
    log(f"边界修复：{dedupe_count} 处")
    log(f"编码器：{encoder_label}")
    log(f"输出质量：{quality_labels.get(args.quality, args.quality)}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Split a video into shots with PySceneDetect.")
    parser.add_argument("input", type=Path, help="Input video file")
    parser.add_argument("-o", "--output", type=Path, help="Output directory")
    parser.add_argument("--detector", choices=["content", "adaptive"], default="content")
    parser.add_argument("--threshold", type=float, default=50.0, help="ContentDetector threshold. Higher cuts less.")
    parser.add_argument(
        "--adaptive-threshold",
        type=float,
        default=4.0,
        help="AdaptiveDetector threshold. Higher cuts less.",
    )
    parser.add_argument("--min-scene-len", type=float, default=1.6, help="Minimum shot length in seconds.")
    parser.add_argument("--accurate", action="store_true", help="Re-encode for more accurate boundaries.")
    parser.add_argument("--no-split", action="store_true", help="Only write reports/keyframes; do not export clips.")
    parser.add_argument("--no-keyframes", action="store_true", help="Do not export keyframe images.")
    parser.add_argument("--boundary-dedupe-frames", type=int, default=5, help="Compare this many edge frames to remove duplicate boundary frames.")
    parser.add_argument("--merge-shorter-than", type=float, default=2.0, help="Merge shots shorter than this many seconds into the previous shot.")
    parser.add_argument("--encoder", default="auto", choices=["auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"])
    parser.add_argument("--quality", default="balanced", choices=["fast", "balanced", "quality"])
    return parser.parse_args(argv)


def main():
    split_video_from_args(parse_args())


if __name__ == "__main__":
    main()
