# open-autoediting

![混剪工具箱的切片工作区](docs/workspace.png)

open-autoediting 是一款本地 MP4 视频处理工具。桌面端使用 Tauri，视频处理由 Python、PySceneDetect 和 FFmpeg 完成。安装后可离线使用，无需配置 API 密钥。

源码版本：`0.8.0`

[使用指南](docs/user-guide.md) · [开发与调试](CONTRIBUTING.md) · [架构](docs/architecture.md) · [切片算法](docs/scene-detection.md) · [测试计划](docs/test-plan.md) · [打包与发布](docs/packaging.md)

支持平台：

```text
macOS:   Apple Silicon / arm64
Windows: x86_64
```

安装后的桌面应用已包含 Python 视频引擎、ffmpeg 和 ffprobe，普通用户不需要另行安装这些工具。

## 功能

- 点击选择或拖拽导入多个 MP4。
- 单独运行镜头切片，或继续批量生成混剪。
- 实时显示处理日志和混剪渲染百分比。
- 支持在处理弹层中取消正在运行的任务。
- 自动生成素材缩略图。
- 素材不满足混剪条件时，提示调整时长、片段数或来源限制。
- 参数修改自动保存在本机，编码器和画质由三种模式共享。
- 根据编码器、质量档和 CPU 核数动态安排 1～4 个并行任务。
- 混剪输出为 `1080×1920` 竖屏，横屏素材等比缩放后补边。裂变可以选择竖屏或横屏。
- 自动选择硬件编码器，失败时回退到 `libx264`。
- 支持中文、空格和常见特殊字符路径。

完整版本记录见 [CHANGELOG.md](CHANGELOG.md)。

## 混剪工作流程

```text
TypeScript 界面
  → Tauri / Rust 参数校验与进程调度
  → Python 视频引擎
  → PySceneDetect 检测候选切点，智能模式再检查场景连续性
  → FFmpeg 导出切片
  → 组合策略筛选
  → FFmpeg 输出竖屏混剪
```

详细模块职责和运行时行为见 [docs/architecture.md](docs/architecture.md)。

## 桌面应用

| 模式 | 输入 | 输出 |
|---|---|---|
| 混剪 | 多个原视频 | 自动切片后，按选定策略生成短视频 |
| 切片 | 一个或多个原视频 | 按原视频分组的镜头片段 |
| 裂变 | 开头、中间、结尾三个片段目录 | 按组合生成视频及来源清单 |

裂变直接使用已有片段，具体步骤见[用户指南](docs/user-guide.md#8-裂变模式)。混剪和切片的操作如下。

1. 添加或拖入一个或多个 MP4。
2. 选择输出文件夹。
3. 在右侧调整当前任务的参数。编码器、画质和开发者模式位于右上角“通用设置”。
4. 点击“开始混剪”或“开始切片”。
5. 在处理弹层查看实时日志。
6. 完成后点击“打开文件夹”查看本次输出。

切片和混剪共享素材、输出目录与切片参数，切换时自动保留。

桌面端默认参数：

```text
smart_split: true  # 桌面请求中的 smartSplit，命令行使用 --smart-split
merge_shorter_than: 0
boundary_dedupe_frames: 0
strategy1_enabled: true
strategy2_enabled: true
strategy1_count: 8
strategy2_count: 8
middle_count: 3
body_count: 4
min_duration: 16
max_duration: 32
min_clip_duration: 1.2
min_sources: 2
max_source_ratio: 0.75
encoder: auto
quality: quality
seed: 20260626
```

桌面端默认使用智能推荐，逐个分析视频。也可以选择精细或粗略，或展开高级设置自行调整。选择预设会关闭合并短片段和边界去重。

## 本地开发

项目仓库为 [kinaschen/open-autoediting](https://github.com/kinaschen/open-autoediting)。首次克隆可运行

```bash
git clone https://github.com/kinaschen/open-autoediting.git
cd open-autoediting
```

已有克隆可以保留原目录名。在包含 `package.json` 的项目根目录执行下列命令即可。可用 `git remote -v` 核对远程地址。

### 前置环境

- Node.js 22.13+（22.x）或 24 及以上版本，以及 npm
- Rust 工具链
- Python 3.10 或更高版本（推荐 3.12，与 CI 一致）
- [uv](https://docs.astral.sh/uv/)

同步前端和 Python 依赖：

```bash
npm ci
uv --project engine --cache-dir engine/.uv-cache sync --locked --python 3.12
```

首次运行桌面端前，按[开发指南](CONTRIBUTING.md)准备平台对应的 FFmpeg 和引擎。只调试切片算法可直接使用下面的 Python 入口。

开发模式：

```bash
npm run tauri:dev
```

只构建前端：

```bash
npm run build
```

## Python 一键入口

处理当前目录中的所有 MP4：

```bash
uv --project engine --cache-dir engine/.uv-cache run python engine/run_pipeline.py \
  --config engine/config.yaml \
  --input-dir . \
  --output-root outputs
```

只处理指定文件：

```bash
uv --project engine --cache-dir engine/.uv-cache run python engine/run_pipeline.py \
  --config engine/config.yaml \
  --input video_a.mp4 video_b.mp4 \
  --output-root outputs
```

按桌面端的智能推荐方式切片，跳过混剪：

```bash
uv --project engine --cache-dir engine/.uv-cache run python engine/run_pipeline.py \
  --config engine/config.yaml \
  --input video_a.mp4 video_b.mp4 \
  --output-root outputs \
  --split-only --smart-split
```

配置优先级为：

```text
命令行参数 > engine/config.yaml > 代码内置默认值
```

`engine/config.yaml` 面向命令行批处理，默认每种策略生成 20 条、使用 `balanced` 质量；它与桌面端的交互默认值不同。桌面端也会加载这个配置文件，但会用界面参数覆盖质量、生成数量等字段。

## 输出目录

默认只交付 MP4。单个视频切片直接输出为 `原名_001.mp4`，多个视频按原名分组。混剪按策略命名为 `固定首尾_001.mp4` 或 `固定开头_001.mp4`，裂变命名为 `裂变_001.mp4`。混剪和裂变直接写入所选目录。

可填写文件前缀。每个目录按前缀分别续号，已有成品会保留。编号从 001 开始，界面示例不代表下一个实际编号。

在“通用设置”开启“开发者模式”后，额外导出 CSV 和 JSON 至 `开发者报告/任务_…/`。报告可能包含本地路径，请先核对再分享。

命令行一键入口支持 `--file-prefix`、`--developer-mode`、`--temp-dir`、`--group-shots auto|always|never` 和 `--keep-shots`。低层切片脚本仍生成供混剪读取的场景文件。

## 切片规则

桌面端默认启用智能推荐。命令行需显式添加 `--smart-split`，此时不使用手动阈值和最小间隔。详见[切片算法与调试](docs/scene-detection.md)。手动模式使用 PySceneDetect `ContentDetector`，命令行默认值如下：

```text
threshold: 50
min_scene_len: 1.6 秒
merge_shorter_than: 0 秒
boundary_dedupe_frames: 0 帧
```

处理顺序：

1. 智能推荐对比相邻帧及附近画面的变化，按每条视频的候选切点密度选择检测阈值，最小切点间隔为 1 秒。再对比切点两侧的背景色块、整体配色和人脸出现情况，尽量保留同场景下的讲解和动作。
2. 手动模式先按固定阈值检测，再在镜头内部补充明显跳剪。完全没有切点时尝试降低阈值和自适应检测。
3. 仅在开启合并时按设定时长合并短片段。
4. 导出切片，按需检查边界重复帧，写入镜头报告。

常用调法：

```bash
# 切得更细
--threshold 26 --min-scene-len 0.3

# 切得更粗
--threshold 60 --min-scene-len 2

# 强制使用软件编码
--encoder libx264
```

## 混剪规则

当前有两种策略：

桌面端默认使用智能混剪，目标共 16 条，每条 16–32 秒。系统按可用片段时长调整片段数量，两种策略可以互相补足。切换到“手动设置”可单独启用策略、指定各自的条数和片段数。命令行可传入 `--auto-mix-count 16` 启用智能混剪。

### 策略 1：固定开头和结尾

- 使用某个来源的第一个可用片段作为开头。
- 使用同一来源的最后一个可用片段作为结尾。
- 中间片段从所有来源的中段素材池中选择。

文件名：

```text
固定首尾_001.mp4
```

### 策略 2：固定开头，自由组合主体

- 使用某个来源的第一个可用片段作为开头。
- 后续片段从所有非开头片段中选择。

文件名：

```text
固定开头_001.mp4
```

每个候选序列还必须满足：

- 总时长在 `min_duration` 和 `max_duration` 之间。
- 来源数量不少于 `min_sources`。
- 单一来源片段占比不超过 `max_source_ratio`。
- 同一条混剪内不重复使用同一切片。
- 整批任务中不重复生成相同片段序列。

少于 2 个可用切片的素材来源会被跳过；跳过后剩余来源少于 `min_sources` 时，任务会失败并在日志中说明原因。

手动模式生成方案前会先检查片段数量、时长范围、来源数和来源占比是否存在明显冲突。只有一种策略不可行时，程序会继续生成另一种策略，并在桌面端显示“部分完成”和实际条数。候选选择会优先满足时长与来源约束，每条目标最多尝试 100 次。

混剪渲染会通过 FFmpeg 进度协议汇总显示整批百分比。取消任务时，桌面端会终止 Python 及其启动的 FFmpeg 子进程；未完成的临时成片不会替换上一批成功结果。

## 单独运行子工具

单独切一个视频：

```bash
uv --project engine --cache-dir engine/.uv-cache run python \
  engine/shot_split_pyscenedetect.py input.mp4 \
  -o outputs/manual-shots \
  --threshold 50 \
  --merge-shorter-than 2.0 \
  --encoder auto \
  --quality balanced \
  --accurate
```

单独切片默认会在输出目录下额外生成 `keyframes/`；传入 `--no-keyframes` 可以关闭。

基于已有切片目录混剪：

```bash
uv --project engine --cache-dir engine/.uv-cache run python \
  engine/mix_shots.py outputs/batch_main/shots \
  -o outputs/manual-mixes \
  --per-strategy 8 \
  --min-duration 16 \
  --max-duration 32
```

手动生成预览页：

```bash
uv --project engine --cache-dir engine/.uv-cache run python \
  engine/make_preview.py outputs/manual-mixes
```

`make_preview.py` 需要目标目录中已有 `manifest.json`，生成结果为同目录下的 `preview.html`。一键流程没有生成关键帧时，预览页仍能播放成片和显示来源统计，但片段卡片不会有关键帧图片。

## 编码器

`--encoder auto` 会按平台尝试可用编码器：

```text
macOS:          h264_videotoolbox → libx264
Windows:        h264_nvenc → h264_amf → h264_qsv → libx264
其他平台:       h264_nvenc → h264_qsv → libx264
```

自动模式会先做短视频编码探测。硬件编码失败时，实际切片或混剪也会用相同参数重试 `libx264`。所有 H.264 输出显式使用 `yuv420p`。

可在仓库根目录单独验证本机能力。第一条命令返回通过试编码的编码器列表，第二条返回自动模式的首选项或 `unavailable`。

```bash
uv --project engine run --locked python engine/run_pipeline.py --probe-encoders
uv --project engine run --locked python engine/run_pipeline.py --probe-encoder
```

质量档：

- `fast`：优先速度。
- `balanced`：速度和画质平衡。
- `quality`：优先画质，处理更慢。

## 临时文件

每次任务独立生成切片。中间文件在任务临时目录处理，正常退出时清理。缩略图通过 FFmpeg 管道直接返回前端。

## 自动化测试

在项目根目录安装依赖后，可运行与 CI 一致的代码检查。

```bash
npm run check:version
npm run lint
npm run build
npm run test:ui
uv --project engine run --locked --python 3.12 ruff check --config engine/pyproject.toml engine scripts
cargo fmt --manifest-path src-tauri/Cargo.toml --check
cargo clippy --locked --manifest-path src-tauri/Cargo.toml --all-targets -- -D warnings
cargo test --locked --manifest-path src-tauri/Cargo.toml
```

CI 在签出后扫描当前文件。公开仓库前另行运行 `gitleaks git --log-opts="--all" --redact=100` 检查本地所有引用的历史。发布前请阅读[第三方组件清单](THIRD_PARTY_NOTICES.md)。

测试在本地运行，无需云端凭据。执行视频处理测试前，请确认 FFmpeg 和 FFprobe 可用。

Windows PowerShell

```powershell
$env:PYTHONPATH = "engine"
uv --project engine run --frozen --python 3.12 python -m unittest discover -s engine/tests -v
```

macOS / Bash

```bash
PYTHONPATH=engine uv --project engine run --frozen --python 3.12 python -m unittest discover -s engine/tests -v
```

CI 在执行 Rust 检查前会构建目标平台的引擎资源。测试覆盖场景连续性、切片边界、编码器探测、素材目录碰撞、自动续号、本次素材隔离、旧结果清理、无有效组合错误、JSON/CSV 报告和无音轨混剪。

## 打包

### 本地打包当前平台

准备好[构建环境](docs/packaging.md)后，在项目根目录运行以下命令。macOS 首次使用前先运行 `npm ci`。

```bash
npm run release:local
```

脚本根据 Node.js 的系统和架构选择打包流程，使用当前工作区代码，包含未提交的修改。首次构建需要联网下载依赖，不会触发 GitHub Actions 或上传安装包。同版本安装包会被覆盖。

| 平台 | 输出文件 |
| --- | --- |
| macOS ARM64 | `release/open-autoediting_<version>_aarch64.dmg` |
| Windows x64 | `release/混剪工具箱_<version>_x64-setup.exe` |

### 只推送代码

在本地 `main` 上执行 `git push --no-follow-tags origin main`。这会触发常规检查，不会上传本地版本标签或创建 Release。源码版本、Git 标签和公开安装包可能处于不同阶段。

### GitHub Actions 双平台发版

推送与 `package.json` 版本一致的 `v<版本>` 标签，或在 Actions → Desktop Release 手动运行。Windows x64 和 macOS ARM64 并行构建，成功后将 EXE、DMG 和各自的 SHA-256 校验文件上传至同一份 Release 草稿，测试后手动发布。

也可用 Bash 和已登录的 GitHub CLI 触发当前分支的远端构建并下载两个安装包到 `release/`。

```bash
npm run release:desktop
```

原命令 `npm run release:windows` 同样触发双平台构建，只下载 Windows 安装包。

完整发布说明见 [docs/packaging.md](docs/packaging.md)，发包前测试见 [docs/test-plan.md](docs/test-plan.md)。

## 常见问题

### 切片太碎或太粗

同一段讲解被切得太碎时，先选“智能推荐”。需要拆出动作跳剪或不足 1 秒的镜头时选“精细”。手动调参时，先检查最小切点间隔和短片段合并，再调整灵敏度。

### 混剪数量少于设置值

生成数量是目标值，不是无条件保证值。素材数量、片段时长、最少来源数、单来源占比和成片时长约束可能让有效组合不足；日志会输出实际生成数量。

### 硬件编码失败

保留 `encoder=auto` 可以自动回退。仍有问题时显式选择 `libx264`，兼容性最好，但速度较慢。

### macOS 提示应用无法打开

当前测试包没有 Apple Developer ID 签名和 notarization。测试阶段可尝试右键打开；正式对外发布前需要完成签名和公证。

### Windows 日志或中文文件名乱码

保留完整日志和原始文件名。当前 Rust 和 Python 层都已做 UTF-8 与系统本地编码兜底，日志可以用于判断问题来自 sidecar 还是 FFmpeg 子进程。

## 目录说明

```text
src/                         TypeScript 前端
src-tauri/                   Tauri / Rust 桌面壳
engine/                      Python 视频处理引擎
scripts/                     版本、sidecar 和安装包构建脚本
tools/ffmpeg/                打包使用的 ffmpeg / ffprobe
sidecars/                    PyInstaller sidecar 压缩包
docs/architecture.md         架构与运行时说明
docs/packaging.md            打包与发布说明
docs/test-plan.md            真机冒烟测试清单
CHANGELOG.md                 版本记录
```

## 致谢

感谢 Brandon Castellano 和 [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) 的所有贡献者。本项目使用 PySceneDetect 检测候选切点，部分功能设计也参考了该项目。

PySceneDetect 采用 BSD-3-Clause 许可证，详见[版权声明和许可全文](THIRD_PARTY_NOTICES.md#pyscenedetect)。

## 许可和贡献

项目自有源码采用 [MIT 协议](LICENSE)。随安装包分发的 FFmpeg、Python 运行时等组件使用各自的许可，详见[第三方组件清单](THIRD_PARTY_NOTICES.md)。提交问题和改动前请阅读[贡献指南](CONTRIBUTING.md)。
