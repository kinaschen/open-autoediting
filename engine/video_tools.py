import csv
import html
import json
import locale
import math
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from functools import lru_cache
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent


def configure_stdio():
    """Force UTF-8 text pipes so Windows file names survive stdout/stderr."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
            except Exception:
                pass


configure_stdio()


# 镜头报告的统一字段顺序。JSON、CSV 和后续混剪都会按这套字段读写，
# 这样脚本之间串起来时不需要再猜字段含义。
SCENE_FIELDS = [
    "index",
    "start",
    "end",
    "duration",
    "start_timecode",
    "end_timecode",
    "video",
    "keyframe",
]


def local_executable_candidates(name):
    suffixes = [".exe", ""] if platform.system().lower() == "windows" else [""]
    roots = []
    for root in [
        PROJECT_DIR,
        Path.cwd(),
        Path(sys.executable).resolve().parent,
        Path(sys.executable).resolve().parent.parent.parent,
    ]:
        if root not in roots:
            roots.append(root)

    folders = []
    for root in roots:
        folders.extend(
            [
                root / "tools" / "ffmpeg" / "bin",
                root / "tools" / "ffmpeg",
                root / "bin",
            ]
        )
    for folder in folders:
        for suffix in suffixes:
            yield folder / f"{name}{suffix}"


@lru_cache(maxsize=None)
def executable(name):
    """确定 ffmpeg/ffprobe 路径。

    macOS 优先用 Homebrew/PATH，避免 Apple Silicon 机器误用项目内的 x86_64 包。
    Windows 优先用项目内置 exe，方便把项目拷到新机器后直接运行。
    """
    env_name = f"{name.upper()}_BIN"
    env_value = os.environ.get(env_name)
    if env_value:
        return env_value

    system = platform.system().lower()
    if system == "darwin":
        found = shutil.which(name)
        if found:
            return found

    for candidate in local_executable_candidates(name):
        if candidate.is_file():
            return str(candidate)

    found = shutil.which(name)
    if found:
        return found

    raise FileNotFoundError(
        f"找不到 {name}，请将它放入 tools/ffmpeg/bin、bin，或设置环境变量 {env_name}。"
    )


def ffmpeg_bin():
    return executable("ffmpeg")


def ffprobe_bin():
    return executable("ffprobe")


def subprocess_options():
    options = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "check": False,
    }
    if platform.system().lower() == "windows":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    return options


def decode_process_output(value):
    if value is None or isinstance(value, str):
        return value

    encodings = ["utf-8", locale.getpreferredencoding(False)]
    if platform.system().lower() == "windows":
        encodings.extend(["mbcs", "gbk"])

    tried = set()
    for encoding in encodings:
        if not encoding or encoding in tried:
            continue
        tried.add(encoding)
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
        except LookupError:
            continue
    return value.decode("utf-8", errors="replace")


def decode_completed_process(result):
    result.stdout = decode_process_output(result.stdout)
    result.stderr = decode_process_output(result.stderr)
    return result


def run_command(cmd, timeout=3600):
    try:
        return decode_completed_process(subprocess.run(cmd, timeout=timeout, **subprocess_options()))
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{Path(cmd[0]).stem} 处理超时（{timeout} 秒），请检查素材和磁盘。") from error


def run_binary_command(cmd, timeout=60):
    result = subprocess.run(cmd, timeout=timeout, **subprocess_options())
    result.stderr = decode_process_output(result.stderr)
    return result


def ffmpeg_command(*args):
    return [ffmpeg_bin(), "-hide_banner", "-nostdin", *args]


def clean_output_metadata_args():
    """Prevent source identifiers/comments from surviving any video export path."""
    return [
        "-map_metadata", "-1",
        "-map_metadata:s", "-1",
        "-map_chapters", "-1",
        "-metadata", "comment=",
        "-metadata:s", "comment=",
    ]


def ffprobe_command(*args):
    return [ffprobe_bin(), *args]


def require_ok(result, label):
    if result.returncode != 0:
        raise RuntimeError(f"{label}执行失败：\n{result.stderr.strip()}")


def run_with_auto_encoder_fallback(cmd_factory, label, encoder, runner=None):
    """Run an encode command, retrying auto hardware choices with libx264."""
    runner = runner or run_command
    actual = resolve_encoder(encoder)
    result = runner(cmd_factory(encoder))
    if result.returncode == 0:
        return

    # A second full render cannot fix a full or unwritable destination.
    if any(reason in result.stderr.lower() for reason in (
        "no space left on device", "disk quota exceeded", "permission denied",
        "read-only file system", "disk full", "not enough space on the disk",
    )):
        require_ok(result, label)

    if encoder == "auto" and actual != "libx264":
        print(f"warning: {actual} 编码失败，本次改用 libx264", flush=True)
        fallback_result = runner(cmd_factory("libx264"))
        if fallback_result.returncode == 0:
            return
        raise RuntimeError(
            f"{label}使用 {actual} 编码失败，改用 libx264 后仍然失败：\n"
            f"{fallback_result.stderr.strip()}\n\n"
            f"{actual} 的原始错误：\n{result.stderr.strip()}"
        )

    require_ok(result, label)


def run_command_with_progress(cmd, total_duration, progress_callback, stall_seconds=300):
    """运行 FFmpeg 并解析 `-progress`，按整数百分比回调。"""
    progress_cmd = [
        *cmd[:-1],
        "-progress",
        "pipe:1",
        "-nostats",
        "-loglevel",
        "error",
        cmd[-1],
    ]
    process = subprocess.Popen(
        progress_cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stderr_chunks = deque(maxlen=32)

    def drain_stderr():
        if process.stderr:
            while chunk := process.stderr.read(16384):
                stderr_chunks.append(chunk)

    stderr_reader = threading.Thread(target=drain_stderr, daemon=True)
    stderr_reader.start()
    finished = threading.Event()
    last_change = time.monotonic()
    last_time = -1
    stalled = False

    def watchdog():
        nonlocal stalled
        while not finished.wait(min(5, stall_seconds)):
            if time.monotonic() - last_change >= stall_seconds and process.poll() is None:
                stalled = True
                process.kill()
                return

    monitor = threading.Thread(target=watchdog, daemon=True)
    monitor.start()
    last_percent = -1
    stdout_lines = deque(maxlen=256)
    try:
        if process.stdout:
            for raw_line in process.stdout:
                line = decode_process_output(raw_line).strip()
                stdout_lines.append(line)
                if line.startswith(("out_time_us=", "out_time_ms=")):
                    try:
                        elapsed = int(line.split("=", 1)[1]) / 1_000_000
                        percent = min(99, max(0, round(elapsed / total_duration * 100)))
                    except (ValueError, ZeroDivisionError):
                        continue
                    if elapsed > last_time:
                        last_time = elapsed
                        last_change = time.monotonic()
                    if percent >= last_percent + 2:
                        last_percent = percent
                        progress_callback(percent)
            process.stdout.close()

        return_code = process.wait()
    finally:
        finished.set()
        monitor.join()
        if process.poll() is None:
            process.kill()
            process.wait()
    stderr_reader.join()
    if process.stderr:
        process.stderr.close()
    if stalled:
        raise RuntimeError(f"FFmpeg 连续 {stall_seconds} 秒无渲染进度，已停止。请检查素材或切换 CPU 编码。")
    if return_code == 0:
        progress_callback(100)
    stderr = b"".join(stderr_chunks)
    return subprocess.CompletedProcess(
        progress_cmd,
        return_code,
        "\n".join(stdout_lines),
        decode_process_output(stderr),
    )


@lru_cache(maxsize=1)
def ffmpeg_encoders():
    result = run_command(ffmpeg_command("-encoders"), timeout=10)
    require_ok(result, "读取 FFmpeg 编码器列表")
    return result.stdout


def has_encoder(name):
    return name in ffmpeg_encoders()


def encoder_probe_args(encoder):
    if encoder == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", "5000k", "-allow_sw", "0"]
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-b:v", "0"]
    if encoder == "h264_amf":
        return video_encode_args(encoder)
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", "25"]
    if encoder == "libx264":
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22"]
    raise ValueError(f"不支持的编码器：{encoder}")


@lru_cache(maxsize=None)
def encoder_works(encoder):
    """实际试编码一小段测试视频，确认硬件编码器真的能用。"""
    if not has_encoder(encoder):
        return False
    try:
        result = run_command(
            ffmpeg_command(
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1080x1920:rate=30",
                "-t",
                "0.2",
                *encoder_probe_args(encoder),
                "-f",
                "null",
                "-",
            ),
            timeout=12,
        )
    except (TimeoutError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def hardware_encoders():
    system = platform.system()
    if system == "Darwin":
        return ("h264_videotoolbox",)
    if system == "Windows":
        return ("h264_nvenc", "h264_amf", "h264_qsv")
    return ("h264_nvenc", "h264_qsv")


def available_encoders():
    """按自动选择的优先顺序返回所有试编码通过的编码器。"""
    return [name for name in (*hardware_encoders(), "libx264") if encoder_works(name)]


def resolve_encoder(encoder):
    """根据用户选择和当前机器能力，确定实际使用的视频编码器。"""
    if encoder != "auto":
        return encoder
    return next((name for name in hardware_encoders() if encoder_works(name)), "libx264")


def recommended_worker_count(encoder, quality, task_count):
    """根据实际编码器、质量档和 CPU 数量控制并发，避免四路重编码压垮机器。"""
    if task_count <= 0:
        return 0
    actual = resolve_encoder(encoder)
    cpu_count = os.cpu_count() or 2
    if actual != "libx264":
        limit = 2
    elif quality == "quality":
        limit = max(1, min(2, cpu_count // 6))
    elif quality == "balanced":
        limit = max(1, min(3, cpu_count // 4))
    else:
        limit = max(1, min(4, cpu_count // 3))
    return min(task_count, limit)


def video_encode_args(encoder="auto", quality="balanced"):
    """返回 ffmpeg 视频编码参数。

    quality 只表达大致取向：fast 更快，balanced 默认平衡，quality 更清晰。
    不同硬件编码器支持的参数不同，所以这里集中维护，避免各脚本散落魔法参数。
    """
    actual = resolve_encoder(encoder)
    if actual == "libx264":
        presets = {"fast": "ultrafast", "balanced": "veryfast", "quality": "slow"}
        crfs = {"fast": "22", "balanced": "18", "quality": "16"}
        return ["-c:v", "libx264", "-preset", presets[quality], "-crf", crfs[quality], "-pix_fmt", "yuv420p"]

    if actual == "h264_videotoolbox":
        bitrates = {"fast": "4500k", "balanced": "7000k", "quality": "10000k"}
        return ["-c:v", "h264_videotoolbox", "-b:v", bitrates[quality], "-allow_sw", "1", "-pix_fmt", "yuv420p"]

    if actual == "h264_nvenc":
        presets = {"fast": "p1", "balanced": "p4", "quality": "p6"}
        cqs = {"fast": "24", "balanced": "21", "quality": "18"}
        return ["-c:v", "h264_nvenc", "-preset", presets[quality], "-cq", cqs[quality], "-b:v", "0", "-pix_fmt", "yuv420p"]

    if actual == "h264_amf":
        bitrate = {"fast": "4500k", "balanced": "7000k", "quality": "10000k"}[quality]
        return ["-c:v", actual, "-b:v", bitrate, "-pix_fmt", "yuv420p"]

    if actual == "h264_qsv":
        qualities = {"fast": "28", "balanced": "23", "quality": "20"}
        return ["-c:v", "h264_qsv", "-global_quality", qualities[quality], "-pix_fmt", "yuv420p"]

    raise ValueError(f"不支持的编码器：{actual}")


def seconds_to_timecode(seconds):
    ms = round(seconds * 1000)
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def probe_duration(input_path):
    result = run_command(
        ffprobe_command(
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(input_path),
        ), timeout=30
    )
    require_ok(result, "读取视频时长")
    return float(result.stdout.strip())


class InvalidVideo(ValueError):
    """Metadata indicates that a particular input cannot be used."""


def probe_video_info(input_path):
    try:
        duration, rate = _read_video_info(input_path)
        if not all(math.isfinite(v) and v > 0 for v in (duration, rate)):
            raise ValueError("时长或帧率无效")
        return duration, rate
    except (ValueError, KeyError, IndexError, ZeroDivisionError, TypeError) as error:
        raise InvalidVideo(f"{input_path.name} 缺少有效的视频信息") from error


def inspect_inputs(paths):
    """Keep input order and skip only failed media probes."""
    usable = {}
    for path in paths:
        try:
            usable[path] = probe_video_info(path)
        except (InvalidVideo, TimeoutError) as error:
            print(f"warning: 已跳过素材《{path.name}》：{error}", flush=True)
    if paths and not usable:
        raise ValueError("没有可读取的 MP4 视频，请检查素材是否完整。")
    return usable


def _read_video_info(input_path):
    """一次 ffprobe 调用同时取时长和帧率，比分两次调用更快。"""
    result = run_command(
        ffprobe_command(
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "format=duration:stream=r_frame_rate",
            "-of", "json",
            str(input_path),
        ), timeout=30
    )
    if result.returncode:
        raise InvalidVideo(f"{input_path.name} 无法读取视频信息：{result.stderr.strip()}")
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])
    rate_str = data["streams"][0]["r_frame_rate"]
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        frame_rate = float(num) / float(den)
    else:
        frame_rate = float(rate_str)
    return duration, frame_rate


def probe_av_info(input_path):
    """Return duration and whether the file contains at least one audio stream."""
    result = run_command(
        ffprobe_command(
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(input_path),
        ), timeout=30
    )
    require_ok(result, "读取视频音频信息")
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])
    has_audio = any(stream.get("codec_type") == "audio" for stream in data.get("streams", []))
    return duration, has_audio


def probe_video_size(input_path):
    result = run_command(
        ffprobe_command(
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(input_path),
        ), timeout=30
    )
    require_ok(result, "读取视频尺寸")
    width, height = result.stdout.strip().split(",")[:2]
    return int(width), int(height)


def probe_frame_rate(input_path):
    result = run_command(
        ffprobe_command(
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=r_frame_rate",
            "-of",
            "csv=p=0",
            str(input_path),
        ), timeout=30
    )
    require_ok(result, "读取视频帧率")
    value = result.stdout.strip()
    if "/" in value:
        numerator, denominator = value.split("/", 1)
        return float(numerator) / float(denominator)
    return float(value)


def scene_record(index, start, end):
    duration = end - start
    return {
        "index": index,
        "start": round(start, 3),
        "end": round(end, 3),
        "duration": round(duration, 3),
        "start_timecode": seconds_to_timecode(start),
        "end_timecode": seconds_to_timecode(end),
    }


def split_clip(
    input_path,
    output_path,
    start,
    end,
    accurate,
    encoder="auto",
    quality="balanced",
    normalize=True,
    target_width=1080,
    target_height=1920,
):
    """从原视频里导出一段指定时间范围，默认开启 1080x1920 归一化以支持后续秒级 Stream Copy 混剪。"""
    duration = max(0.001, end - start)
    if accurate:
        # 镜头时间码四舍五入到毫秒。向前留 1ms，避免 FFmpeg 在 1.667s
        # 这样的切点跳过首帧。归一化后再按 30fps 限制帧数，避免串入下一镜头。
        start = max(0.0, start - 0.001)
        output_frames = max(1, round(duration * 30))
        if normalize:
            duration = output_frames / 30
        # 检查原始文件是否有音频
        _, has_audio = probe_av_info(input_path)

        def build_cmd(selected_encoder):
            cmd = [
                *ffmpeg_command(
                    "-y",
                    "-ss",
                    str(start),
                    "-t",
                    str(duration),
                    "-i",
                    str(input_path),
                )
            ]

            # FFmpeg requires all inputs before output options such as -vf and -map.
            if normalize and not has_audio:
                cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

            if normalize:
                vf = (
                    f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,"
                    f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,"
                    f"setsar=1,fps=30,trim=end_frame={output_frames},format=yuv420p"
                )
                cmd.extend(["-vf", vf])

            cmd.extend([
                "-map",
                "0:v:0",
                *video_encode_args(selected_encoder, quality),
            ])

            if has_audio:
                cmd.extend([
                    "-map",
                    "0:a:0",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    "-b:a",
                    "160k",
                ])
            elif normalize:
                # 原始视频无音频时生成静音音轨，保持编码统一性
                cmd.extend([
                    "-t",
                    str(duration),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    "-map",
                    "1:a:0",
                    "-shortest",
                ])

            cmd.extend([
                "-avoid_negative_ts",
                "make_zero",
                *clean_output_metadata_args(),
                str(output_path),
            ])
            return cmd

        run_with_auto_encoder_fallback(build_cmd, f"导出切片 {output_path.name}", encoder)
        return
    else:
        cmd = [
            *ffmpeg_command(
                "-y",
                "-ss",
                str(start),
                "-t",
                str(duration),
                "-i",
                str(input_path),
            ),
        ]
        cmd.extend(["-c", "copy", "-avoid_negative_ts", "make_zero"])
        cmd.extend(clean_output_metadata_args())
    cmd.append(str(output_path))
    require_ok(run_command(cmd), f"导出切片 {output_path.name}")


def extract_keyframe(input_path, output_path, timestamp):
    cmd = [
        *ffmpeg_command(
        "-y",
        "-ss",
        str(timestamp),
        "-i",
        str(input_path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output_path),
        ),
    ]
    require_ok(run_command(cmd), f"导出关键帧 {output_path.name}")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_csv(path, fieldnames, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_scene_reports(output_dir, scenes):
    write_json(output_dir / "scenes.json", scenes)
    write_csv(output_dir / "scenes.csv", SCENE_FIELDS, scenes)


def fast_concat_clips(sequence, output_path, list_path, progress_callback=None):
    """极速流复制拼接 (-c copy)：适用于尺寸、比例、帧率、编码参数已归一化的片段。"""
    lines = []
    for clip in sequence:
        escaped = str(clip.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        *ffmpeg_command(
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            *clean_output_metadata_args(),
            str(output_path),
        )
    ]
    result = run_command(cmd)
    require_ok(result, f"极速拼接视频 {output_path.name}")
    if progress_callback:
        progress_callback(100.0)


def concat_clips(sequence, output_path, list_path, encoder="auto", quality="balanced"):
    """快速拼接：仅用于尺寸、比例、编码参数已经一致的片段。"""
    lines = []
    for clip in sequence:
        escaped = str(clip.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def build_cmd(selected_encoder):
        return [
            *ffmpeg_command(
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            *video_encode_args(selected_encoder, quality),
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            *clean_output_metadata_args(),
            str(output_path),
            ),
        ]

    run_with_auto_encoder_fallback(build_cmd, f"拼接视频 {output_path.name}", encoder)


def concat_clips_normalized(
    sequence,
    output_path,
    list_path,
    target_width,
    target_height,
    encoder="auto",
    quality="balanced",
    progress_callback=None,
    transition="none",
):
    """先把每个片段统一到同一个画布，再进行拼接。

    横屏和竖屏素材混用时要走这条路径。每个输入都会等比缩放、补边到目标画布，
    再统一帧率和像素格式，最后在一个 ffmpeg filter graph 里拼接。
    """
    lines = []
    cmd = ffmpeg_command("-y")
    for clip in sequence:
        cmd.extend(["-i", str(clip)])
        escaped = str(clip.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    filters = []
    pairs = []
    total_duration = 0.0
    clip_durations = []
    edge_fades = transition in {"fade_in_out", "crossfade_fade_in_out"}
    crossfade = transition in {"crossfade", "crossfade_fade_in_out"}
    for index, clip in enumerate(sequence):
        # force_original_aspect_ratio=decrease 用来保留原片比例。
        # pad 把画面居中补到最终画布；setsar=1 避免播放器/平台按奇怪的
        # 显示比例元数据解释视频。
        duration, has_audio = probe_av_info(clip)
        clip_durations.append(duration)
        total_duration += duration
        video_effects = []
        audio_effects = []
        if edge_fades and index == 0:
            video_effects.append(f"fade=t=in:st=0:d={min(0.3, duration / 2):.6f}")
            audio_effects.append(f"afade=t=in:st=0:d={min(0.3, duration / 2):.6f}")
        if edge_fades and index == len(sequence) - 1:
            fade_duration = min(0.3, duration / 2)
            video_effects.append(f"fade=t=out:st={max(0.0, duration - fade_duration):.6f}:d={fade_duration:.6f}")
            audio_effects.append(f"afade=t=out:st={max(0.0, duration - fade_duration):.6f}:d={fade_duration:.6f}")
        video_suffix = ("," + ",".join(video_effects)) if video_effects else ""
        filters.append(
            f"[{index}:v]"
            f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,"
            f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS{video_suffix}[v{index}]"
        )
        if has_audio:
            audio_suffix = ("," + ",".join(audio_effects)) if audio_effects else ""
            filters.append(
                f"[{index}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"asetpts=PTS-STARTPTS{audio_suffix}[a{index}]"
            )
        else:
            audio_suffix = ("," + ",".join(audio_effects)) if audio_effects else ""
            filters.append(
                f"anullsrc=channel_layout=stereo:sample_rate=48000,"
                f"atrim=duration={duration:.6f},asetpts=PTS-STARTPTS{audio_suffix}[a{index}]"
            )
        pairs.append(f"[v{index}][a{index}]")

    if crossfade and len(sequence) >= 2:
        current_video = "v0"
        current_audio = "a0"
        timeline_duration = clip_durations[0]
        for index in range(1, len(sequence)):
            fade_duration = min(0.3, clip_durations[index - 1] / 2, clip_durations[index] / 2)
            offset = max(0.0, timeline_duration - fade_duration)
            next_video = "outv" if index == len(sequence) - 1 else f"vx{index}"
            next_audio = "outa" if index == len(sequence) - 1 else f"ax{index}"
            filters.append(
                f"[{current_video}][v{index}]xfade=transition=fade:duration={fade_duration:.6f}:offset={offset:.6f}[{next_video}]"
            )
            filters.append(
                f"[{current_audio}][a{index}]acrossfade=d={fade_duration:.6f}:curve1=tri:curve2=tri[{next_audio}]"
            )
            timeline_duration += clip_durations[index] - fade_duration
            current_video, current_audio = next_video, next_audio
        total_duration = timeline_duration
    else:
        filters.append(f"{''.join(pairs)}concat=n={len(sequence)}:v=1:a=1[outv][outa]")
    def build_cmd(selected_encoder):
        encode_cmd = list(cmd)
        encode_cmd.extend(
            [
                "-filter_complex",
                ";".join(filters),
                "-map",
                "[outv]",
                "-map",
                "[outa]",
                *video_encode_args(selected_encoder, quality),
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-t",
                f"{total_duration:.6f}",
                "-shortest",
                "-movflags",
                "+faststart",
                *clean_output_metadata_args(),
                str(output_path),
            ]
        )
        return encode_cmd

    runner = None
    if progress_callback:
        def runner(progress_cmd):
            return run_command_with_progress(progress_cmd, total_duration, progress_callback)
    run_with_auto_encoder_fallback(
        build_cmd,
        f"拼接视频 {output_path.name}",
        encoder,
        runner=runner,
    )


def edge_frames(input_path, edge, frame_count, size=64):
    """抽取 clip 开头或结尾的少量小图帧，用来做边界相似度比较。"""
    seconds = max(0.2, frame_count / 30.0 + 0.1)
    frame_bytes = size * size * 3
    cmd = ffmpeg_command("-loglevel", "error")
    if edge == "tail":
        cmd.extend(["-sseof", f"-{seconds}"])
    cmd.extend(["-i", str(input_path)])
    if edge == "head":
        cmd.extend(["-t", str(seconds)])
    cmd.extend(
        [
            "-vf",
            f"fps=30,scale={size}:{size}:force_original_aspect_ratio=decrease,"
            f"pad={size}:{size}:(ow-iw)/2:(oh-ih)/2",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    result = run_binary_command(cmd)
    require_ok(result, f"edge frames {input_path}")
    raw = result.stdout
    frames = [
        raw[index : index + frame_bytes]
        for index in range(0, len(raw), frame_bytes)
        if len(raw[index : index + frame_bytes]) == frame_bytes
    ]
    if edge == "tail":
        return frames[-frame_count:]
    return frames[:frame_count]


def normalized_mse(left, right):
    return sum((a - b) * (a - b) for a, b in zip(left, right, strict=False)) / (len(left) * 255 * 255)


def detect_boundary_overlap(prev_clip, next_clip, max_frames=5, threshold=0.003):
    """比较前一个 clip 尾部和后一个 clip 头部，返回重复帧数量。"""
    prev_frames = edge_frames(prev_clip, "tail", max_frames)
    next_frames = edge_frames(next_clip, "head", max_frames)
    limit = min(len(prev_frames), len(next_frames), max_frames)
    best = 0
    for count in range(1, limit + 1):
        pairs = zip(prev_frames[-count:], next_frames[:count], strict=False)
        scores = [normalized_mse(left, right) for left, right in pairs]
        if scores and max(scores) <= threshold:
            best = count
    return best


def resolve_existing_path(path):
    resolved = path.expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(resolved)
    return resolved


def html_escape(value):
    return html.escape(str(value), quote=True)


def slugify(value, max_length=80):
    safe = []
    for char in value:
        if char.isascii() and char.isalnum():
            safe.append(char)
        elif "\u4e00" <= char <= "\u9fff":
            safe.append(char)
        else:
            safe.append("_")
    slug = "_".join(part for part in "".join(safe).split("_") if part)
    return slug[:max_length] or "video"
