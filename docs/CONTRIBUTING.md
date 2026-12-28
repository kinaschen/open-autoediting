# 参与混剪工具箱开发

从[项目说明](../README.md)了解运行环境，按[架构说明](architecture.md)定位模块。提交 Issue 时附上系统、版本、操作步骤、编码器、预期和实际结果。切片问题请标出原片时间点，说明希望保留连续段落还是单独拆出镜头。

## 准备开发环境

在项目根目录安装依赖。CI 使用 Node.js 22、Python 3.12 和 Rust stable。

```bash
npm ci
uv --project engine sync --locked --python 3.12
```

如果本机配置了其他包索引，`uv sync --locked` 可能要求重新解析依赖。先用 `uv --project engine lock --check --default-index https://pypi.org/simple` 对照锁文件来源。若检查通过，可在当前终端下指定同一索引后重试，无需修改项目锁文件。

- Bash / zsh 使用 `export UV_DEFAULT_INDEX=https://pypi.org/simple`。
- PowerShell 使用 `$env:UV_DEFAULT_INDEX = "https://pypi.org/simple"`。

只改前端时，可以用 `npm run dev` 检查布局。浏览器没有 Tauri 的文件选择、系统探测和视频处理能力。验证这些功能需要 `npm run tauri:dev`。

| 平台 | 准备媒体工具 | 构建 Python 引擎 |
| --- | --- | --- |
| Apple Silicon Mac | `bash scripts/setup_ffmpeg_mac.sh` | `npm run build:engine:mac-arm64` |
| Windows x64，PowerShell | `.\scripts\setup_ffmpeg.ps1` | `npm run build:engine:windows-x64` |

桌面调试时优先执行本机已构建的 `video-engine`。修改 Python 后若界面仍表现为旧逻辑，先查看启动日志，再重建对应平台的引擎。只调切片算法可直接运行[单视频对比命令](architecture.md#快速比较同一条素材)，无需反复生成安装包。

## 修改后验证

| 改动 | 本地检查 |
| --- | --- |
| 前端和设置 | 依次运行 `npm run lint`、`npm run build`、`npm run test:ui`。UI 测试读取构建后的 `dist/` |
| Python 引擎 | 在根目录运行 `uv --project engine run --locked ruff check --config engine/pyproject.toml engine scripts`，再进入 `engine/` 运行 `uv run --locked python -m unittest discover -s tests -v` |
| 桌面壳与请求字段 | 准备本机资源后运行 `cargo test --locked --manifest-path src-tauri/Cargo.toml`，再检查对应的 TypeScript 请求、Rust 参数和 Python 解析 |
| 版本与打包 | `npm run check:version`，按[打包说明](packaging.md)本地试包，再执行[真机测试](#安装包验收) |

完整检查见 [Checks 工作流](../.github/workflows/ci.yml)。自动化测试和实际安装验收分开记录。涉及素材处理时，说明平台、输入帧率、切片模式、是否使用硬件编码和未验证项。

## 安装包验收

从同一个 Release 草稿下载 Windows x64 安装包和 Apple 芯片 Mac 的 DMG，按[打包说明](packaging.md#核对草稿附件)校验 SHA-256。在两个平台分别测试，记录版本、文件哈希、系统、编码器和结果。替换附件后重新验收。

1. 在没有系统 Python、uv 和 FFmpeg 的环境中安装、启动和卸载。核对应用版本，检查是否白屏或崩溃。
2. 用含中文、空格和特殊字符的路径，分别点击和拖拽导入 MP4，检查缩略图和日志。
3. 用有声和无音轨视频测试切片，播放结果并核对镜头边界。再分别运行混剪和裂变，核对成片数量、画幅、声音和输出位置。
4. 重复运行同一任务，确认文件续号且旧成品保留。中途取消一次，检查临时文件清理和再次启动。
5. 验证自动编码在硬件编码器不可用时回退到 `libx264`。遇到崩溃、静默失败或成品损坏时暂停发布。

## 提交与发布

每个 PR 尽量只处理一个问题。提交前运行 `git diff --cached --check` 和 `git diff --cached --name-only`。提交源代码、测试、必要的锁文件与文档。新增运行时依赖时同步[第三方组件清单](THIRD_PARTY_NOTICES.md)。

不要提交个人配置、凭据、客户素材、开发者报告、安装包或编译后的引擎。分享日志前去掉绝对路径、客户信息和凭据。优先使用合成视频复现。

只同步主分支时使用 `git push --no-follow-tags origin main`。推送版本标签或手动运行 Desktop Release 会构建双平台安装包并尝试创建或更新 Release 草稿。详见[发布流程](packaging.md)。
