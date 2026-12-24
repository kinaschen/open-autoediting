"""Configuration values, parsing and CLI overrides for the video pipeline."""

import argparse
import json
import sys
from pathlib import Path

DEFAULTS = {
    "input_dir": Path("."),
    "input_files": [],
    "output_root": Path("outputs"),
    "batch_name": "",
    "python": sys.executable,
    "threshold": 50.0,
    "min_scene_len": 1.6,
    "merge_shorter_than": 2.0,
    "boundary_dedupe_frames": 5,
    "per_strategy": 8,
    "strategy1_enabled": True,
    "strategy2_enabled": True,
    "strategy1_count": None,
    "strategy2_count": None,
    "middle_count": 3,
    "body_count": 4,
    "min_duration": 16.0,
    "max_duration": 32.0,
    "min_clip_duration": 1.2,
    "min_sources": 2,
    "max_source_ratio": 0.75,
    "encoder": "auto",
    "quality": "balanced",
    "seed": 20260626,
}

PATH_KEYS = {"input_dir", "output_root"}
TYPE_CASTERS = {
    "batch_name": str,
    "python": str,
    "threshold": float,
    "min_scene_len": float,
    "merge_shorter_than": float,
    "boundary_dedupe_frames": int,
    "per_strategy": int,
    "strategy1_enabled": bool,
    "strategy2_enabled": bool,
    "strategy1_count": int,
    "strategy2_count": int,
    "middle_count": int,
    "body_count": int,
    "min_duration": float,
    "max_duration": float,
    "min_clip_duration": float,
    "min_sources": int,
    "max_source_ratio": float,
    "encoder": str,
    "quality": str,
    "seed": int,
}
CHOICES = {
    "encoder": {"auto", "libx264", "h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf"},
    "quality": {"fast", "balanced", "quality"},
}


def parse_config_scalar(value):
    """解析 config.yaml 里的简单标量值，避免额外引入 YAML 依赖。"""
    value = value.strip()
    if not value:
        return ""
    if value[0] in {"'", '"'} and value[-1:] == value[0]:
        return value[1:-1]

    lowered = value.lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    if lowered in {"null", "none"}:
        return None

    try:
        if any(char in value for char in (".", "e", "E")):
            return float(value)
        return int(value)
    except ValueError:
        return value


def read_config(path):
    """读取扁平 config.yaml 或 JSON 配置。"""
    if not path:
        return {}
    config_path = path.expanduser().resolve()
    if not config_path.exists():
        raise FileNotFoundError(config_path)

    text = config_path.read_text(encoding="utf-8")
    if config_path.suffix.lower() == ".json" or text.lstrip().startswith("{"):
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError(f"配置文件 {config_path} 的顶层内容必须是 JSON 对象。")
        return data

    data = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValueError(f"配置文件 {config_path} 第 {line_number} 行应使用“键: 值”格式。")
        key, value = line.split(":", 1)
        key = key.strip().replace("-", "_")
        data[key] = parse_config_scalar(value)
    return data


def cast_config_value(key, value):
    if key in PATH_KEYS:
        return Path(value)
    caster = TYPE_CASTERS.get(key)
    if not caster:
        raise ValueError(f"未知配置项：{key}")
    if caster is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.lower()
            if lowered in {"true", "yes", "on", "1"}:
                return True
            if lowered in {"false", "no", "off", "0"}:
                return False
        raise ValueError(f"配置项 {key} 必须为 true 或 false。")
    return caster(value)


def merge_args_with_config(cli_args):
    """优先级：命令行 > config 文件 > 内置默认值。"""
    config = read_config(cli_args.config)
    values = dict(DEFAULTS)
    config.pop("cache", None)  # Accept settings files from older versions.
    for key, value in config.items():
        values[key] = cast_config_value(key, value)

    for key, value in vars(cli_args).items():
        if key == "config" or value is None:
            continue
        values[key] = value

    for key, choices in CHOICES.items():
        if values[key] not in choices:
            raise ValueError(f"配置项 {key} 必须是 {sorted(choices)} 之一，当前值为 {values[key]!r}。")

    values["config"] = str(cli_args.config) if cli_args.config else ""
    return argparse.Namespace(**values)
