# 项目架构

## 目标

open-autoediting 在本地完成镜头检测、切片、批量混剪和裂变。应用运行和本地打包均无需云服务凭据。

- 视频和处理结果留在用户本机。
- 普通用户不需要配置 Python 或 FFmpeg。
- macOS 和 Windows 使用相同的业务流程。
- 命令行脚本仍可独立运行和调参。

## 组件

### TypeScript 前端

`src/main.ts` 负责模式切换、表单校验和事件绑定。`header.ts` 渲染模式导航，`workspace.ts` 组织素材、目录和底栏，`settings.ts` 渲染模式参数及通用设置抽屉。

- `src/videos.ts` 处理导入、拖放、列表和缩略图，所有导入共用一个每批最多 4 个文件的队列。
- `src/tasks.ts` 启动和取消任务，接收引擎事件。
- `src/taskPanel.ts` 展示日志、进度和结果。日志及进度按动画帧合并更新，收起面板后可从顶部重新打开。
- `src/state.ts` 管理表单和任务状态，区分页面刷新与任务局部更新。

职责：

- 选择、拖拽、移除和清空 MP4。
- 保存最近一次输出目录。
- 有效输入自动写入本地存储。切片和混剪共享素材、输出目录、切片参数。裂变使用独立目录，提交任务时读取公共编码和画质。
- 由 `src/taskPanel.ts` 根据处理结果和日志识别策略不匹配，展示调整建议。
- 默认按总条数进行智能混剪，手动模式保留独立策略卡片。
- 调用 Tauri command。
- 监听 `pipeline-log` 事件并更新处理弹层。
- 汇总 FFmpeg 进度并提供任务取消按钮。
- 展示完成状态、复制日志和打开输出目录。

界面没有使用前端框架，`render()` 直接生成页面 HTML，主表单事件由应用根节点代理。视频控件在渲染后通过 `bindVideoControls()` 绑定。

### Tauri / Rust

入口：`src-tauri/src/lib.rs`

前端可调用以下 Tauri 命令。

```text
run_pipeline          启动 Python 视频流水线
run_fission           组合开头、中间和结尾片段
collect_input_videos  扫描文件和目录，去重并筛选 MP4
cancel_pipeline       终止当前 Python/FFmpeg 任务树
generate_thumbnails   调用 FFmpeg 生成素材缩略图
system_overview       检测本机处理器和显卡
probe_encoder         返回通过试编码的编码器列表（按自动选择优先级排序）
get_disk_free_space   查询可用磁盘空间
open_dir              用 Finder (/usr/bin/open) 或 ShellExecuteW 打开结果目录
```

主要职责：

- 校验输入文件、MP4 扩展名、输出目录和时长范围。
- 定位开发环境或正式包中的引擎资源，针对 Sidecar 自动赋予 UNIX `0o755` 执行权限。
- 准备 App Data 下的引擎工作区。
- 选择预构建 sidecar、uv 或系统 Python 启动方式。
- 向 Python 注入 UTF-8 和 FFmpeg 环境变量。
- 同时读取 stdout/stderr，转换为前端实时日志事件，并在捕获 Panic / Err 时将完整 Traceback 同步推送到前端日志面板。
- 把处理引擎放入独立进程组，并支持跨平台终止整个任务树。
- 从 Python stdout 中解析批次、shots 和 mixes 路径。
- 解析每种策略的目标与实际生成数量，供前端展示完整或部分完成状态。

### 两条跨层调用链

| 功能 | 前端 | Rust | 引擎 |
| --- | --- | --- | --- |
| 智能切片 | `src/tasks.ts` 提交 `PipelineRequest.smartSplit` | `models.rs` 映射到 `smart_split`，为真时追加 `--smart-split` | `run_pipeline.py` 为每条输入创建独立参数，调用 `smart_scenes()` |
| 编码器检测 | `src/system.ts` 打开通用设置时调用 `probe_encoder` | `commands/pipeline.rs` 解析 JSON 数组为 `Vec<String>` | `--probe-encoders` 调用 `available_encoders()`，逐个执行 FFmpeg 试编码 |

旧请求缺少 `smartSplit` 时，Rust 按手动模式处理。桌面端全新配置默认开启。升级时，`src/state.ts` 只把旧版标准组合（50、1.6 秒、2 秒、5 帧）迁移到智能推荐，其他已保存的切片参数沿用手动模式。

`system_overview` 提供 CPU 和显卡信息。下拉框以实际试编码结果为准，`auto` 由界面补充。前端在当前会话复用检测结果，点击“重新检测”会重新获取硬件信息并启动新的引擎进程。成功返回的列表不含原选项时，保存为自动选择。调用失败则保留原配置。空数组表示没有任何编码器通过检测。旧命令 `--probe-encoder` 只返回一个字符串，不可与列表接口混用。

### Python 流水线

入口：`engine/run_pipeline.py`。配置解析由 `engine/pipeline_config.py` 负责，命令行参数优先于配置文件和内置默认值。

职责：

- 合并配置文件和命令行参数。
- 选择输入视频。
- 创建批次输出目录。
- 根据编码器、质量档和 CPU 核数动态并行切片。
- 混剪模式在切片后调用混剪模块，`--split-only` 在切片完成后返回。
- `--fission` 直接调用 `engine/fission.py`，跳过镜头检测、切片和混剪策略选择。

当前入口不会自动调用 `make_preview.py`，也不会生成批次 summary。

### 镜头切片

入口：`engine/shot_split_pyscenedetect.py`

智能模式依次执行候选切点检测和场景连续性判断。精细、粗略和手动模式按画面变化检测，使用不同的阈值和间隔。两条路径共用短片段合并、导出和边界去重。算法、适用范围和复现命令见[切片算法与调试](scene-detection.md)。

流水线设置 `no_keyframes=True`。独立切片脚本默认生成 `keyframes/`、`scenes.csv` 和 `scenes.json`。桌面端默认只交付 MP4。

### 混剪

入口：`engine/mix_shots.py`

职责：

- 从切片目录读取 `scenes.json`。
- 过滤过短片段和不可用来源。
- 用固定随机种子生成两类候选序列。
- 智能模式通过 `--auto-mix-count` 指定总数，轮换策略与开头来源，优先补充使用较少的来源，保留符合时长和占比限制的组合。连续多轮无新方案时提前结束。
- 手动模式在选片前检查片段数、时长、来源数和来源占比的可行性。
- 按时长与来源约束构造候选，避免纯随机反复碰撞。
- 校验序列去重、时长、最少来源数和单来源占比。
- 先串行生成方案，保证随机结果可复现。
- 动态并行调用 FFmpeg，并输出每条任务的渲染百分比。
- 在临时目录完成全部渲染后再续号交付。
- 输出 `manifest.json` 和 `manifest.csv`。

### 视频工具

入口：`engine/video_tools.py`

职责：

- 定位 ffmpeg 和 ffprobe。
- 运行命令并处理平台日志编码。
- 探测视频时长、帧率、尺寸和编码器。
- 构造不同编码器的参数。
- 在自动硬件编码失败时回退到 `libx264`。
- 切片、拼接、竖屏归一化和边界帧比较。

## 运行模式

### 开发模式

Rust 按顺序尝试：

1. `bin/<target>/video-engine/video-engine`
2. 可用的 `uv`
3. `PYTHON_BIN` 或 `python3`

FFmpeg 使用项目内 `tools/ffmpeg/bin/` 下的目标平台二进制。

### 正式安装包

Tauri 把资源目录中的内容准备到 App Data：

```text
<app-data>/engine/
  run_pipeline.py
  pipeline_config.py
  shot_split_pyscenedetect.py
  mix_shots.py
  fission.py
  delivery.py
  make_preview.py
  video_tools.py
  config.yaml
  pyproject.toml
  uv.lock
  tools/ffmpeg/bin/...
  bin/<target>/video-engine/...
```

之后优先执行解压后的 `video-engine`。目标机器不需要 Python 或 uv。应用标识为 `app.openautoediting.desktop`。

## 数据流

一次混剪任务：

1. 前端把绝对素材路径、输出目录和参数传给 `run_pipeline`。
2. Rust 验证请求并启动 sidecar。
3. Python 准备用户选择的输出目录；只有命令行显式设置批次名时才额外分组。
4. 每个素材写入独立切片目录。
5. 混剪模块加载所有可用切片并生成候选序列。
6. FFmpeg 输出最终 MP4。
7. `manifest.json` 记录每条成片的来源和片段顺序。
8. Python 输出结果目录标记，Rust 解析后返回前端。
9. 前端提供“打开文件夹”和日志查看入口。

## 输出契约

默认只交付 MP4。单个视频切片直接输出为 `原名_001.mp4`，多个视频按原名分组。混剪按策略命名为 `固定首尾_001.mp4` 或 `固定开头_001.mp4`，裂变命名为 `裂变_001.mp4`。混剪和裂变直接写入所选目录。

可填写文件前缀。每个目录按前缀分别续号，已有成品会保留。编号从 001 开始，界面示例不代表下一个实际编号。

在“通用设置”开启“开发者模式”后，额外导出 CSV 和 JSON 至 `开发者报告/任务_…/`。报告可能包含本地路径，请先核对再分享。

## 并发与可复现性

- 切片：每个输入视频相互独立，动态选择 1～4 线程。
- 组合：串行执行，共享随机数生成器和 `seen` 集合。
- 渲染：候选序列确定后动态选择 1～4 线程；硬件编码默认最多 2 路。
- 缩略图：Rust 为每个素材创建工作线程。
- 固定 `seed` 可复现组合顺序，但源文件、切片参数或可用编码结果变化仍会改变最终产物。

## 成品交付

`delivery.py` 只在当前任务工作目录中读取场景和成品清单。新文件优先使用同盘硬链接发布，跨盘时独占创建文件后复制。两种方式遇到重名都会继续递增编号。缩略图由 FFmpeg 管道传递，不写入持久目录。

## 当前边界

- 只接受 MP4 输入。
- 混剪输出为 `1080×1920`。裂变界面支持 `9:16` 和 `16:9`，默认短边为 1080。命令行还可用 `--target-width 720` 选择 720 短边。
- 桌面端可在高级设置中调整灵敏度、最小切点间隔、短片段合并和边界去重。随机种子与检测器类型不在界面中开放。
- macOS 仅支持 arm64，Windows 仅支持 x86_64。
- macOS 默认使用临时签名，未使用 Developer ID 签名或公证。
- Python 单元测试和 FFmpeg 无音轨集成测试位于 `engine/tests/`；桌面安装和平台行为仍需按真机测试计划验证。
