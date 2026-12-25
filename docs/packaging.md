# 桌面应用打包与发布

桌面应用使用 Tauri 2。Python 流水线由 PyInstaller 构建为 `video-engine` sidecar，FFmpeg 工具也会随安装包分发。

版本号以根目录 `package.json` 为准。

## 支持目标

```text
macOS:   aarch64-apple-darwin
Windows: x86_64-pc-windows-msvc
```

当前不提供 Intel Mac、Windows arm64 或 Linux 安装包。

## 发布产物

```text
macOS:   release/open-autoediting_<version>_aarch64.dmg
Windows: release/混剪工具箱_<version>_x64-setup.exe
```

仓库中 `release/`、`bin/`、`dist-engine/`、`build-engine/` 和平台 sidecar 都是本地构建产物，不提交 Git。

## 打包资源

```text
sidecars/
  aarch64-apple-darwin/video-engine.zip
  x86_64-pc-windows-msvc/video-engine.zip

tools/ffmpeg/bin/
  ffmpeg
  ffprobe
  ffmpeg.exe
  ffprobe.exe
```

`scripts/build_engine.py` 使用 PyInstaller `--onedir` 构建 sidecar，然后把整个 `video-engine` 目录压缩为 zip。不同操作系统的 sidecar 必须在对应系统上构建，不能交叉复用。

正式运行时，Tauri 会把脚本、FFmpeg 和 sidecar 准备到系统 App Data 下的 `engine` 工作区。脚本和工具文件发生变化时会同步覆盖；sidecar 使用 zip 内容指纹作为解压标记，内容变化时会重新解压，即使新旧 zip 大小相同也不会继续使用旧引擎。

## 版本管理

发布前核对 `package.json`、`package-lock.json` 和 `src-tauri/Cargo.toml` 的桌面版本号。修改版本后检查 Git 差异，确认锁文件与版本提交一致。

```bash
node -p "require('./package.json').version"
rg '^version = ' src-tauri/Cargo.toml engine/pyproject.toml
git status --short
```

Python 引擎版本在 `engine/pyproject.toml` 中独立维护。安装包文件名使用桌面版本号。

## macOS arm64

### 前置条件

- Apple Silicon Mac
- Node.js、npm
- Rust stable 和 `aarch64-apple-darwin` target
- Python 3.9+
- uv
- 首次构建需要从 npm 下载约 94 MB 的媒体工具包。开发时可单独运行 `bash scripts/setup_ffmpeg_mac.sh`。

安装依赖并构建：

```bash
npm install
uv --project engine --cache-dir engine/.uv-cache sync --frozen
npm run build:engine:mac-arm64
npm run tauri:build:mac-arm64
```

构建过程：

1. PyInstaller 生成 macOS arm64 `video-engine`。
2. sidecar 压缩到 `sidecars/aarch64-apple-darwin/video-engine.zip`。
3. 构建脚本校验媒体工具包的 SHA-512，安装 ARM64 版 FFmpeg 和 FFprobe，并准备许可与源码。
4. Tauri 合并 Info.plist，打包 zh-Hans.lproj 并签名。默认使用本机临时签名，可通过 APPLE_SIGNING_IDENTITY 指定证书。
5. 应用通过 codesign 严格验证后，脚本用 hdiutil 将应用和 Applications 快捷方式打包为 DMG，写入 `release/`。

主要产物：

```text
bin/aarch64-apple-darwin/video-engine/video-engine
sidecars/aarch64-apple-darwin/video-engine.zip
src-tauri/target/aarch64-apple-darwin/release/bundle/macos/open-autoediting.app
release/open-autoediting_<version>_aarch64.dmg
```

当前 DMG 没有 Apple Developer ID 签名和 notarization，仅用于内部测试。正式分发前需补充签名、公证和失败处理。

## Windows x86_64

### 本地打包

安装 Node.js、npm、uv、Rust stable MSVC x64、Visual Studio C++ 构建工具和 Windows SDK。在项目根目录打开 PowerShell，运行

```powershell
npm.cmd run release:windows:local
```

`scripts/build_windows_local.ps1` 会安装锁定的依赖，使用 Python 3.12 构建引擎，缺少 FFmpeg 或 FFprobe 时下载 FFmpeg 8.1.1。脚本检查引擎不含 `.env` 并运行 `--help`，再调用 Tauri 生成 NSIS 安装包。结果写入 `release/混剪工具箱_<version>_x64-setup.exe`，同版本文件会被覆盖。

本地打包使用当前工作区，包含未提交的修改。首次构建需要联网下载依赖，不需要云服务凭据，也不会上传文件。下载 FFmpeg 压缩包后，脚本会在解压前核对 SHA256。

### GitHub Actions 远程打包

Windows 安装包通过 `.github/workflows/build-windows.yml` 在 `windows-latest` 构建。工作流会：

1. 安装 Node.js 22、uv 和 Rust stable。
2. 执行 `npm ci` 和 `uv --project engine sync --frozen --python 3.12`。
3. 下载 Windows FFmpeg 8.1.1 essentials。
4. 在 Windows 上构建 Python sidecar。
5. 构建 Tauri x64 NSIS 安装包。
6. 在私有仓库额外保存名为 `windows-installer` 的 artifact。将安装包和同名 `.sha256` 文件上传至 `v<版本>` 的草稿 Release。若该版本已公开，工作流会停止，避免覆盖已发布的文件。

### 一键触发并下载

前置条件：

- 已安装并登录 GitHub CLI `gh`。
- 当前分支和待发布提交已 push。
- 远端仓库允许手动触发 `Build Windows` workflow。

运行：

```bash
npm run release:windows
```

脚本会触发工作流，等待结束后下载当前版本的 open-autoediting 安装包到 `release/`。

### 手动触发

```bash
gh workflow run build-windows.yml
gh run list --workflow=build-windows.yml --limit=5
gh run watch <run-id>
gh run download <run-id> -n windows-installer -D release/
```

不要在 macOS 上尝试生成 Windows PyInstaller exe 或 MSVC Tauri 产物。

## 发包前检查

```bash
npm run build
uv --project engine run --frozen python -m compileall -q -x '[/\\]\.venv[/\\]' engine
git status --short
```

如果 Rust 依赖已完整缓存或网络可用，再执行：

```bash
cargo check --manifest-path src-tauri/Cargo.toml
```

然后分别用最终 DMG 和 NSIS 安装包执行 [test-plan.md](test-plan.md)。

至少确认：

1. 安装包文件名和应用内版本一致。
2. 安装后不依赖系统 Python、uv、ffmpeg。
3. 点击导入和拖拽导入均可用。
4. 切片、混剪和裂变都能完成，无音轨 MP4 可以正常切片。
5. 中文路径、特殊字符文件名和日志显示正常。
6. 打开输出文件夹指向本次真实输出。
7. 硬件编码失败时能回退到 `libx264`。

## 常见问题

### macOS 应用被 Gatekeeper 拦截

当前包没有签名和公证。内部测试可右键打开；正式发布必须配置 Developer ID、签名和 notarization。

### Windows 构建缺少 `link.exe`

本地 Windows 构建需要 Visual Studio Build Tools 的 C++ 工具链。官方 CI 的 `windows-latest` runner 已包含所需 MSVC 环境。

### Windows 外壳能启动，但视频处理失败

优先确认：

```text
sidecars/x86_64-pc-windows-msvc/video-engine.zip
tools/ffmpeg/bin/ffmpeg.exe
tools/ffmpeg/bin/ffprobe.exe
```

sidecar 必须由 Windows 构建。检查处理日志中是否出现“正在准备视频处理引擎”和“视频处理引擎已就绪”。

### 重装后仍像旧版本

正式应用会把引擎同步到 App Data。保留完整启动日志，并检查新安装包是否确实包含更新后的 sidecar zip、Python 脚本和版本号。
