#!/usr/bin/env python3
"""Build the Python video pipeline as a self-contained sidecar executable."""

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def default_target():
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin" and machine in {"arm64", "aarch64"}:
        return "aarch64-apple-darwin"
    if system == "windows" and machine in {"amd64", "x86_64"}:
        return "x86_64-pc-windows-msvc"
    return f"{machine}-{system}"


def main():
    parser = argparse.ArgumentParser(description="Build the video-engine sidecar with PyInstaller.")
    parser.add_argument("--target", default=default_target())
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()

    name = "video-engine"
    dist_dir = ROOT / "dist-engine"
    work_dir = ROOT / "build-engine"
    binary_dir = ROOT / "bin" / args.target / name
    if binary_dir.exists():
        if binary_dir.is_dir():
            shutil.rmtree(binary_dir)
        else:
            binary_dir.unlink()
    binary_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--noconfirm",
        "--name",
        name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--collect-all",
        "scenedetect",
        "--collect-all",
        "cv2",
    ]
    excludes = [
        "tkinter",
        "unittest",
        "pydoc",
        "doctest",
        "matplotlib",
        "scipy",
        "IPython",
        "PIL",
    ]
    for mod in excludes:
        cmd.extend(["--exclude-module", mod])

    cmd.append("--clean")  # 每次强制清缓存，避免旧 .pyc 导致参数变更不生效
    cmd.append(str(ROOT / "engine" / "run_pipeline.py"))

    subprocess.run(cmd, cwd=ROOT, check=True)
    built = dist_dir / name
    if binary_dir.exists():
        shutil.rmtree(binary_dir)
    shutil.copytree(built, binary_dir)
    executable = binary_dir / (f"{name}.exe" if args.target.endswith("windows-msvc") else name)
    executable.chmod(executable.stat().st_mode | 0o755)
    archive_dir = ROOT / "sidecars" / args.target
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_base = archive_dir / name
    archive_path = Path(shutil.make_archive(str(archive_base), "zip", root_dir=binary_dir.parent, base_dir=name))
    print(executable)
    print(archive_path)


if __name__ == "__main__":
    main()
