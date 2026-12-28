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

| 目的 | 操作 | 结果 |
| --- | --- | --- |
| 校验源码版本 | `npm run check:version` | 比较 package.json 版本与 Rust、Python 项目及其锁文件 |
| 本机试包 | `npm run release:local` | 使用工作区内容，输出到 `release/` |
| 只同步代码 | `git push --no-follow-tags origin main` | 更新远端 main，触发 Checks，本地标签不随分支推送 |
| 构建双平台草稿 | 手动运行 Desktop Release，或推送匹配版本的标签 | 使用远端代码，上传安装包和校验文件 |
| 正式公开 | 在 GitHub Releases 核对草稿后手动发布 | 对外提供该版本下载 |

进入下一个补丁版本时，在干净的工作区运行以下命令。只做文档更新或本地编译时无需升版。

```bash
npm version patch --no-git-tag-version
npm run check:version
git status --short
git diff HEAD -- package.json package-lock.json src-tauri/Cargo.toml src-tauri/Cargo.lock engine/pyproject.toml engine/uv.lock
```

npm 更新 `package.json` 和 `package-lock.json`。项目的 `version` 脚本调用 `scripts/bump-version.js`，同步并暂存 Cargo 和 Python 的四个版本文件。检查六个文件，按需更新使用指南后提交。发布前在 GitHub Release 草稿中填写本版变化、兼容性和已知问题。不要在只想推送分支时运行远程打包脚本。

## 本地打包当前平台

按下方说明准备环境后，运行 `npm run release:local`。macOS ARM64 首次需先执行 `npm ci`，随后统一命令会依次构建 Python 引擎和 DMG。Windows x64 会调用 `release:windows:local`，自动安装依赖并生成 EXE。平台按 Node.js 运行时识别，Apple Silicon 请使用原生 ARM64 版 Node.js。同版本安装包会被覆盖。

## macOS arm64

### 前置条件

- Apple Silicon Mac
- Node.js、npm
- Rust stable 和 `aarch64-apple-darwin` target
- Python 3.10+（推荐 3.12，与 CI 一致）
- uv
- 首次构建需要从 npm 下载约 94 MB 的媒体工具包。开发时可单独运行 `bash scripts/setup_ffmpeg_mac.sh`。

安装依赖并构建：

```bash
npm ci
uv --project engine --cache-dir engine/.uv-cache sync --frozen --python 3.12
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
src-tauri/target/aarch64-apple-darwin/release/bundle/macos/混剪工具箱.app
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
- 推送形如 `v<版本>` 的标签。工作流检查名称是否与该提交的 `package.json` 一致。只在本地创建标签不会触发工作流。
- 使用已登录的新版 GitHub CLI 和 Bash 运行 `npm run release:desktop`，等待完成并下载两个安装包至 `release/`。`npm run release:windows` 只下载 EXE，仍构建两个平台。两条命令均使用当前分支的远端提交。

发版前可用下列只读命令核对目标，尤其是已经在本地打过标签的版本。

```bash
tag="v$(node -p "require('./package.json').version")"
git log -1 --oneline
git tag --list "$tag"
git ls-remote origin refs/heads/main "refs/tags/$tag"
```

如果本地已有标签，用 `git show --no-patch "$tag"` 检查目标。只有确定要发版时才推送该标签。已有远端标签指向其他提交时，先核对版本和提交，不要直接强推。手动运行同版本草稿也会检查标签指向。

工作流先执行 `npm run check:version`，然后用 Windows x64 和 macOS ARM64 分别构建引擎、验证启动并打包。Mac 使用临时签名，未公证。各平台的 Actions 构建产物保留 1 天，公开仓库的构建产物在草稿发布前也可被有读取权限的用户下载。

GitHub Release 中的 Windows 安装包使用 `open-autoediting_<version>_x64-setup.exe`，避免中文文件名在上传时被截断。本地构建和 Actions 构建产物仍使用中文名。

两边成功后，工作流使用 GitHub 自带令牌创建或更新同版本草稿，上传 EXE、DMG 和各自的 `.sha256` 文件。若已有同名标签指向其他提交，或版本已经发布，工作流会停止。检查安装包和发布说明后，在 GitHub Releases 手动发布。

### 核对草稿附件

在仓库根目录执行 `gh release view "$tag" --json isDraft,assets --jq '[.isDraft,.assets[].name]'`。应有一个 DMG、一个 EXE 和两份同名 `.sha256`。重跑使用同名覆盖，旧文件名的附件可能残留。下载到空目录核对，避免和本地测试包混淆。

```bash
out=$(mktemp -d)
gh release download "$tag" --dir "$out"
(cd "$out" && shasum -a 256 -c ./*.sha256)
```

`npm run release:desktop` 下载的是当前工作流的 Actions 构建产物，不包含 Release 的校验文件。核验草稿时应使用草稿附件中的英文 EXE 文件名。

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

按贡献指南中的[安装包验收要求](CONTRIBUTING.md#安装包验收)测试最终发布附件。

## 常见问题

### macOS 应用被 Gatekeeper 拦截

默认测试包有临时签名，未使用 Developer ID 签名或公证。可用 `hdiutil verify <DMG路径>` 检查镜像，挂载后用 `codesign --verify --deep --strict <应用路径>` 校验应用完整性。两项检查均不代表已通过 Apple 公证。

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

## 内置 FFmpeg 的查找与替换

Windows x64 使用 [Gyan 8.1.1 essentials](https://www.gyan.dev/ffmpeg/builds/)，macOS arm64 使用 @motionharness/media-darwin-arm64@1.0.0 提供的 FFmpeg 和 FFprobe 9.0.2。详见[第三方组件清单](THIRD_PARTY_NOTICES.md)。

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
