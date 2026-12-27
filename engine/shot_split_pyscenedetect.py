#!/usr/bin/env python3
"""用 PySceneDetect 把单个 MP4 按镜头切成 clip。

脚本会输出一个可复用的切片目录：

clips/      切出来的镜头视频
keyframes/  每个镜头的一张代表帧
scenes.*    给 mix_shots.py 使用的时间码元数据
"""

import argparse
import math
from pathlib import Path
from statistics import median

import cv2
from scenedetect import (
    AdaptiveDetector,
    ContentDetector,
    SceneManager,
    StatsManager,
    open_video,
)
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


def local_cuts(scores, min_frames, threshold, window, *, include_strong=False):
    """在已有镜头内补充跳剪，保留强切点，忽略持续运动和微小波动。"""
    candidates = []
    for frame in range(max(min_frames, window), min(len(scores) - window, len(scores) - min_frames + 1)):
        score = scores[frame]
        if score < max(12, threshold * 0.25):
            continue
        neighbors = scores[frame - window:frame] + scores[frame + 1:frame + window + 1]
        isolated = score * 2 * window >= max(3, threshold * 0.06) * sum(neighbors)
        if score > max(neighbors) and (isolated or (include_strong and score >= threshold)):
            candidates.append(frame)

    # 邻近的多个候选切点优先保留画面差异最大的一个。
    blocked = bytearray(len(scores))
    cuts = []
    for frame in sorted(candidates, key=scores.__getitem__, reverse=True):
        if not blocked[frame]:
            cuts.append(frame)
            blocked[frame - min_frames + 1:frame + min_frames] = b"\1" * (2 * min_frames - 1)
    return sorted(cuts)


def smart_cuts(scores, fps):
    """按每秒候选切点数调整灵敏度，智能模式的切点至少相隔一秒。"""
    window = max(2, round(fps * 0.2))
    min_frames = math.ceil(fps)
    candidates = local_cuts(scores, min_frames, 32, window, include_strong=True)
    density = len(candidates) * fps / max(len(scores), 1)
    if density >= 0.5:
        return candidates, 1.0, 32
    threshold = 40 if density >= 0.2 else 50
    cuts = local_cuts(scores, min_frames, threshold, window, include_strong=True)
    return cuts, 1.0, threshold


def scene_similarity(before, after):
    """比较全画面配色和两侧背景色块。允许人物转头、移动和轻微推拉。"""
    def features(image):
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2Lab)
        hist = cv2.calcHist([lab], [0, 1, 2], None, [8, 12, 12], [0, 256] * 3)
        height, width = lab.shape[:2]
        # 避开下方的字幕、手部和商品条。
        top = lab[:height * 2 // 3]
        edge = max(1, width // 6)
        sides = cv2.hconcat([top[:, :edge], top[:, -edge:]])
        patches = cv2.resize(sides, (8, 15), interpolation=cv2.INTER_AREA)
        colors = patches.reshape(-1, 3).astype("float32")
        colors[:, 0] *= 0.3  # 降低曝光变化的影响
        return hist, colors

    hist_a, patches_a = features(before)
    hist_b, patches_b = features(after)
    distance = cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_BHATTACHARYYA)

    def coverage(left, right):
        distances, _ = cv2.batchDistance(left, right, cv2.CV_32F, K=1)
        return float((distances < 7).mean())

    return distance, min(coverage(patches_a, patches_b), coverage(patches_b, patches_a))


def same_take(before, after, face_detector):
    """画面有跳变，但主体和背景仍延续时，保留这段素材。"""
    changes = [scene_similarity(a, b) for a, b in zip(reversed(before), after, strict=False)]
    distance = median(pair[0] for pair in changes)
    background = median(pair[1] for pair in changes)
    if distance > 0.5 or background < 0.6:
        return False
    if distance < 0.12 and background > 0.9:
        return True
    if face_detector.empty():
        return False

    def face_count(samples):
        hits = 0
        for image in samples:
            height, width = image.shape[:2]
            size = max(24, min(height, width) // 5)
            faces = face_detector.detectMultiScale(
                cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), scaleFactor=1.1,
                minNeighbors=6, minSize=(size, size),
            )
            if any(y + h / 2 < height * 0.65 for _, y, _, h in faces):
                hits += 1
        return hits

    # 只检测脸部是否出现，不识别身份。侧脸或手挡住脸时用更强的场景一致性补偿。
    left, right = face_count(before), face_count(after)
    if distance > 0.4:
        return background >= 0.9 and min(left, right) >= 2
    return max(left, right) >= 2 and (min(left, right) >= 1 or distance < 0.25)


def scene_boundaries(input_path, cuts, fps):
    """顺序解码，只在候选切点两侧各保留三张缩略图，内存不随片长增长。"""
    if not cuts:
        return []
    face_detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    video = cv2.VideoCapture(str(input_path))
    step = max(1, round(fps / 5))
    kept = []
    position = -1
    recent = {}
    try:
        for index, cut in enumerate(cuts):
            # 落在切点上的帧归入后一个镜头。
            pivot = math.ceil(cut / step) * step
            samples = []
            for target in range(pivot - 3 * step, pivot + 3 * step, step):
                if target in recent:
                    samples.append(recent[target])
                    continue
                if target <= position:
                    break
                while position < target:
                    if not video.grab():
                        return kept + cuts[index:]
                    position += 1
                ok, frame = video.retrieve()
                if not ok:
                    break
                height, width = frame.shape[:2]
                scale = 256 / max(height, width)
                size = (max(1, round(width * scale)), max(1, round(height * scale)))
                recent[target] = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
                samples.append(recent[target])
            recent = {i: img for i, img in recent.items() if i >= cut}
            if len(samples) != 6 or not same_take(samples[:3], samples[3:], face_detector):
                kept.append(cut)
    finally:
        video.release()
    return kept


def smart_scenes(input_path):
    video = open_video(str(input_path))
    stats = StatsManager()
    manager = SceneManager(stats_manager=stats)
    manager.add_detector(ContentDetector())
    log(f"正在分析《{input_path.name}》的剪辑节奏…")
    manager.detect_scenes(video=video, show_progress=False)
    scenes = manager.get_scene_list(start_in_scene=True)
    if not scenes:
        raise ValueError("未能解码视频画面")
    start, end = scenes[0][0], scenes[-1][1]
    scores = [stats.get_metrics(i, [ContentDetector.FRAME_SCORE_KEY])[0] or 0.0
              for i in range(start.get_frames(), end.get_frames())]
    candidates, interval, threshold = smart_cuts(scores, video.frame_rate)
    log(f"正在检查 {len(candidates)} 个候选切点，合并同场景的人物动作…")
    cuts = scene_boundaries(input_path, candidates, video.frame_rate)
    log(f"《{input_path.name}》保留 {len(cuts)} 个场景切点，忽略 {len(candidates)-len(cuts)} 个连续画面切点")
    bounds = [start, *(start + frame for frame in cuts), end]
    log(f"智能推荐《{input_path.name}》：最小切点间隔 {interval:g} 秒，检测阈值 {threshold}")
    return list(zip(bounds, bounds[1:], strict=False)), interval, threshold


def detect_scenes(input_path, detector, threshold, min_scene_len, adaptive_threshold):
    """返回一个输入视频的 PySceneDetect 镜头边界。"""
    video = open_video(str(input_path))
    stats = StatsManager() if detector == "content" else None
    scene_manager = SceneManager(stats_manager=stats)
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
    scenes = scene_manager.get_scene_list()
    if stats is None:
        return scenes

    # 复用同一次解码的帧差。没有固定阈值切点时也要检查整段素材。
    result = []
    extra = 0
    for start, end in scenes or scene_manager.get_scene_list(start_in_scene=True):
        cuts = []
        if end.get_frames() - start.get_frames() >= 2 * min_len_frames:
            scores = [stats.get_metrics(i, [ContentDetector.FRAME_SCORE_KEY])[0] or 0.0
                      for i in range(start.get_frames(), end.get_frames())]
            scores[0] = 0.0
            cuts = local_cuts(scores, min_len_frames, threshold, max(2, round(video.frame_rate * 0.2)))
        bounds = [start, *(start + frame for frame in cuts), end]
        result.extend(zip(bounds, bounds[1:], strict=False))
        extra += len(cuts)
    if extra:
        log(f"局部画面变化检测补充 {extra} 个切点")
        return result
    return scenes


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
    """连续短镜头先彼此合并，达到用户设置的时长后重新分段。"""
    scenes = [dict(scene) for scene in scenes]
    if merge_shorter_than <= 0 or len(scenes) < 2:
        return scenes, 0

    merged = []
    for scene in scenes:
        if merged and merged[-1]["duration"] < merge_shorter_than:
            merged[-1]["end"] = scene["end"]
            refresh_scene(merged[-1])
        else:
            merged.append(scene)
    if len(merged) > 1 and merged[-1]["duration"] < merge_shorter_than:
        tail = merged.pop()
        merged[-1]["end"] = tail["end"]
        refresh_scene(merged[-1])

    for new_index, scene in enumerate(merged, start=1):
        scene["index"] = new_index
    merge_count = len(scenes) - len(merged)
    if log_merges and merge_count:
        log(f"已合并 {merge_count} 个短片段")
    return merged, merge_count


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
    if getattr(args, "smart_split", False):
        scene_list, interval, effective_threshold = smart_scenes(input_path)
        effective_detector = "智能推荐"
    else:
        interval = args.min_scene_len
        scene_list, effective_detector, effective_threshold = detect_scenes_with_fallback(
            input_path, args.detector, args.threshold, interval, args.adaptive_threshold, duration,
        )
    log(f"镜头检测完成：发现 {len(scene_list)} 个原始镜头")
    original_scenes = build_scenes(scene_list, duration)
    scenes, merge_count = merge_short_scenes(original_scenes, args.merge_shorter_than)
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
    log(f"最小切点间隔：{interval} 秒")
    log(f"短片段合并阈值：{args.merge_shorter_than} 秒")
    log(f"合并过短片段：{merge_count} 个")
    log(f"边界修复：{dedupe_count} 处")
    log(f"编码器：{encoder_label}")
    log(f"输出质量：{quality_labels.get(args.quality, args.quality)}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Split a video into shots with PySceneDetect.")
    parser.add_argument("input", type=Path, help="Input video file")
    parser.add_argument("-o", "--output", type=Path, help="Output directory")
    parser.add_argument("--smart-split", action="store_true", help="自动分析剪辑节奏")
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
    parser.add_argument("--boundary-dedupe-frames", type=int, default=0, help="Compare this many edge frames to remove duplicate boundary frames.")
    parser.add_argument("--merge-shorter-than", type=float, default=0, help="Group short shots until they reach this duration. Zero disables merging.")
    parser.add_argument("--encoder", default="auto", choices=["auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"])
    parser.add_argument("--quality", default="balanced", choices=["fast", "balanced", "quality"])
    return parser.parse_args(argv)


def main():
    split_video_from_args(parse_args())


if __name__ == "__main__":
    main()
