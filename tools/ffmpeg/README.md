# 项目内置 ffmpeg

这个目录存放桌面应用分发用的 ffmpeg/ffprobe 二进制。正式安装包会把这些文件打进应用资源里，用户不需要额外安装系统 ffmpeg。

当前内置文件：

```text
bin/ffmpeg
bin/ffprobe
bin/ffmpeg.exe
bin/ffprobe.exe
```

来源：

```text
macOS:
  FFmpeg / FFprobe 9.0.2 static arm64
  @motionharness/media-darwin-arm64@1.0.0
  bash scripts/setup_ffmpeg_mac.sh

Windows:
  ffmpeg 8.1.1 essentials build
  https://www.gyan.dev/ffmpeg/builds/
```

macOS 推荐结构：

```text
tools/ffmpeg/bin/ffmpeg
tools/ffmpeg/bin/ffprobe
```

Windows 推荐结构：

```text
tools/ffmpeg/bin/ffmpeg.exe
tools/ffmpeg/bin/ffprobe.exe
```

Python 脚本在 Windows 下按下面顺序查找：

1. `FFMPEG_BIN` / `FFPROBE_BIN`
2. `tools/ffmpeg/bin/`
3. `tools/ffmpeg/`
4. `bin/`
5. 系统 `PATH`

Python 脚本在 macOS 下按下面顺序查找：

1. `FFMPEG_BIN` / `FFPROBE_BIN`
2. Homebrew 或系统 `PATH`
3. `tools/ffmpeg/bin/`
4. `tools/ffmpeg/`
5. `bin/`

对于已打包的 Tauri 应用，`tools/ffmpeg/bin/` 会被复制到应用的 engine workspace，并通过 `FFMPEG_BIN` / `FFPROBE_BIN` 显式传给 Python sidecar。这样可以避免用户机器上的 PATH、Homebrew、winget 或旧版 ffmpeg 影响处理结果。

替换内置版本时需要同时确认：

1. 文件名仍然是 `ffmpeg` / `ffprobe` 或 `ffmpeg.exe` / `ffprobe.exe`。
2. macOS 文件有可执行权限。
3. Windows 文件来自 x86_64 构建。
4. 真机测试中缩略图、切片、混剪都能正常调用 ffmpeg/ffprobe。
