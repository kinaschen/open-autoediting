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

## 本地打包当前平台

按下方说明准备环境后，运行 `npm run release:local`。macOS ARM64 首次需先执行 `npm ci`，随后统一命令会依次构建 Python 引擎和 DMG。Windows x64 会调用 `release:windows:local`，自动安装依赖并生成 EXE。平台按 Node.js 运行时识别，Apple Silicon 请使用原生 ARM64 版 Node.js。同版本安装包会被覆盖。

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

## GitHub Actions 双平台发版

将 `.github/workflows/release.yml` 合入默认分支后，任选一种方式触发 Desktop Release。

- 在 Actions 页面手动运行，选择已推送的分支。
- 推送版本标签，例如版本为 0.6.7 时运行 `git tag v0.6.7 && git push origin v0.6.7`。标签必须与 package.json 一致。
- 使用已登录的新版 GitHub CLI 和 Bash 运行 `npm run release:desktop`，等待完成并下载两个安装包至 `release/`。`npm run release:windows` 只下载 EXE，仍构建两个平台。两条命令均使用当前分支的远端提交。

工作流先执行 `npm run check:version`，然后用 Windows x64 和 macOS ARM64 分别构建引擎、验证启动并打包。Mac 使用临时签名，未公证。各平台的 Actions 构建产物保留 1 天，公开仓库的构建产物在草稿发布前也可被有读取权限的用户下载。

GitHub Release 中的 Windows 安装包使用 `open-autoediting_<version>_x64-setup.exe`，避免中文文件名在上传时被截断。本地构建和 Actions 构建产物仍使用中文名。

两边成功后，工作流使用 GitHub 自带令牌创建或更新同版本草稿，上传 EXE、DMG 和各自的 `.sha256` 文件。若已有同名标签指向其他提交，或版本已经发布，工作流会停止。检查安装包和发布说明后，在 GitHub Releases 手动发布。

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
