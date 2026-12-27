"""Publish finished MP4s without replacing any file in the destination."""

import csv
import os
import re
import shutil
import tempfile
from pathlib import Path

from video_tools import read_json, write_csv, write_json, write_scene_reports


def add_output_options(parser):
    parser.add_argument("--file-prefix", default="")
    parser.add_argument("--developer-mode", action="store_true", help="Export JSON and CSV reports.")
    parser.add_argument("--temp-dir", type=Path)
    parser.add_argument("--group-shots", choices=["auto", "always", "never"], default="auto")
    parser.add_argument("--keep-shots", action="store_true", help="Export intermediate mix clips.")


def work_area(args):
    if getattr(args, "temp_dir", None):
        args.temp_dir = args.temp_dir.expanduser().resolve()
        args.temp_dir.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="open-autoediting-", dir=getattr(args, "temp_dir", None))


def check_space(directory, source_bytes, seconds, quality):
    """Advisory only: variable bitrate and scene complexity affect actual size."""
    bitrate = {"fast": 4.5, "balanced": 7, "quality": 10}[quality]
    estimate = source_bytes + seconds * bitrate * 1_000_000 / 8
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        return
    summary = f"预计占用约 {estimate / 1024**3:.2f} GB，输出盘可用 {free / 1024**3:.2f} GB"
    if estimate > free:
        print(f"warning: 空间可能不足，{summary}。可取消任务后更换输出目录。", flush=True)
    else:
        print(summary, flush=True)


def safe_name(text):
    # Retain readable Unicode, spaces and punctuation in source names.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")[:64].rstrip(" .") or "视频"
    if re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", name, re.I):
        name = "_" + name
    return name


def subfolder(root, name):
    folder = root / name
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or folder.resolve() != folder:
        raise ValueError(f"输出子目录不能是链接：{folder}")
    return folder


class Delivery:
    def __init__(self, root, args):
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.prefix = args.file_prefix.strip()
        if self.prefix and (safe_name(self.prefix) != self.prefix or self.prefix in (".", "..")):
            raise ValueError("文件前缀无效，请使用不超过 64 个字符的合法文件名。")
        self.group = args.group_shots
        self.developer = args.developer_mode
        self.report_dir = None
        self.numbers = {}

    def reports(self):
        if self.report_dir is None:
            base = subfolder(self.root, "开发者报告")
            self.report_dir = Path(tempfile.mkdtemp(prefix="任务_", dir=base))
        return self.report_dir

    def publish(self, source, folder, default):
        prefix = self.prefix or default
        key = (folder, prefix.casefold())
        if key not in self.numbers:
            pattern = re.compile(re.escape(prefix) + r"_([0-9]{1,18})\.mp4", re.I)
            self.numbers[key] = max(
                (int(m[1]) for file in folder.iterdir() if (m := pattern.fullmatch(file.name))),
                default=0,
            )
        while True:
            self.numbers[key] += 1
            dest = folder / f"{prefix}_{self.numbers[key]:03d}.mp4"
            # Link only complete, task-private files on the same volume.
            try:
                os.link(source, dest)
                return dest
            except FileExistsError:
                continue
            except OSError:
                pass  # Cross-volume export or a filesystem without hard links.
            try:
                target = dest.open("xb")
            except FileExistsError:
                continue
            try:
                with target, source.open("rb") as original:
                    shutil.copyfileobj(original, target, 1024 * 1024)
            except BaseException:
                dest.unlink(missing_ok=True)
                self.numbers.pop(key, None)  # Rescan the destination on retry.
                raise
            return dest

    def shots(self, videos, directories, *, intermediate=False):
        base = subfolder(self.root, "中间切片") if intermediate else self.root
        grouped = self.group == "always" or (self.group == "auto" and len(videos) > 1)
        used = set()
        for i, (video, directory) in enumerate(zip(videos, directories, strict=False), 1):
            stem = safe_name(video.stem)
            name = stem
            suffix = 1
            while name.casefold() in used:
                suffix += 1
                name = f"{stem}_{suffix}"
            used.add(name.casefold())
            folder = subfolder(base, name) if grouped else base
            scenes = read_json(directory / "scenes.json")
            for scene in scenes:
                source = directory / f"shot_{scene['index']:03d}.mp4"
                scene["video"] = str(self.publish(source, folder, stem))
            if self.developer:
                report = subfolder(self.reports(), f"{i:03d}_{name}")
                write_scene_reports(report, scenes)
                write_json(report / "source.json", {"source": str(video), "folder": str(folder)})
            print(f"shot_dir: {folder}", flush=True)

    def results(self, staging, *, fission=False):
        rows = read_json(staging / "manifest.json")
        for row in rows:
            source = Path(row["file"])
            if source.resolve().parent != staging.resolve():
                raise ValueError("成品不在当前任务目录中。")
            default = "裂变" if fission else ("固定首尾" if row["strategy"] == 1 else "固定开头")
            row["file"] = str(self.publish(source, self.root, default))
        if self.developer:
            with (staging / "manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                csv_rows = list(reader)
                fields = reader.fieldnames
            if len(csv_rows) != len(rows):
                raise ValueError("成品清单记录数不一致。")
            for item, row in zip(csv_rows, rows, strict=False):
                item["file"] = row["file"]
            write_json(self.reports() / "manifest.json", rows)
            write_csv(self.reports() / "manifest.csv", fields, csv_rows)
        print(f"{'fission_output' if fission else 'mixes'}: {self.root}", flush=True)
