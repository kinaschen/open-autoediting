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

智能模式依次执行候选切点检测和场景连续性判断。精细、粗略和手动模式按画面变化检测，使用不同的阈值和间隔。两条路径共用短片段合并、导出和边界去重。算法、适用范围和复现命令见[切片算法与调试](#切片算法与调试)。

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

## 切片算法与调试

剪辑人员需要能直接挑选的素材。判断切点时，先确认原片中哪些场景应该独立使用，再看应用是否把它们分开。同一机位的一段讲解，即使中间有跳剪，也可能只需要一个片段。切片数量不能单独衡量效果。

### 选择检测路径

| 桌面设置 | 单视频脚本参数 | 行为 |
| --- | --- | --- |
| 智能推荐（默认） | `--smart-split` | 根据每条视频的节奏选阈值，最小切点间隔 1 秒，检查场景连续性 |
| 精细 | `--threshold 26 --min-scene-len 0.3` | 按画面变化拆分，保留更多短镜头和跳剪 |
| 粗略 | `--threshold 60 --min-scene-len 2` | 提高阈值，拉开切点间隔 |
| 高级设置 → 手动设置切点 | `--threshold N --min-scene-len S` | 使用指定阈值和间隔，退出智能模式 |

选择预设会关闭短片段合并和边界去重。两项后处理都能单独开启，不必退出智能模式。精细和粗略不检查人物场景连续性，因此粗略也可能比智能推荐切得更多。

### 从候选切点到成品

入口为 [shot_split_pyscenedetect.py](../engine/shot_split_pyscenedetect.py)。以下数值对应 0.7.5 的实现。

1. **提取变化分数**。智能模式用 PySceneDetect 计算逐帧内容差异。`local_cuts()` 在约前后各 0.2 秒的窗口中找局部峰值。相邻候选点距离不足时优先保留变化更大的点。
2. **按视频选择阈值**。`smart_cuts()` 先以阈值 32 检测。候选密度达到每秒 0.5 个时沿用结果，达到 0.2 但不足 0.5 时用 40 重算，低于 0.2 时用 50 重算。重算复用分数。最小间隔为向上取整的每秒帧数，单段视频不会被强制按秒切开。
3. **检查是否仍在同一场景**。`scene_boundaries()` 再顺序解码一次，在候选点两侧各采样三帧，缩放到长边 256 像素。`same_take()` 比较整体 Lab 颜色直方图和两侧背景色块，并按需调用 OpenCV 正脸检测。对三对画面的差异取中位数，降低单帧遮挡的影响。采样不足时保留候选点。
4. **合并短片段**。仅在 `merge_shorter_than > 0` 时启用。连续短片段累计达到指定时长后重新分段，末尾不足时并入上一段。程序不会自行提高合并时长。
5. **导出与去重**。[video_tools.py](../engine/video_tools.py) 的 `split_clip()` 在精确导出时将起点提前最多 1 毫秒，补偿时间码取整。归一化输出按 30 fps 限制帧数。开启边界去重后会比较相邻片段的尾帧和首帧，可能裁短前一段。

手动路径由 `detect_scenes_with_fallback()` 负责。固定阈值检测后会在镜头内部补充突出的局部变化。素材足够长且完全没有切点时，才会按条件降低阈值并尝试自适应检测。这条路径不会执行智能模式的场景连续性判断。

**能力边界**。人脸检测只判断画面中是否有脸，不识别身份。相似背景下换人、同一人物换背景、侧脸、遮挡和强特效均可能影响结果。人脸检测资源随 OpenCV 打包，检查 `cv2/data/haarcascade_frontalface_default.xml` 是否存在。无人脸时，配色和背景非常接近的画面仍可能合并。

### 快速比较同一条素材

在仓库根目录执行。将 `sample.mp4` 换成有权使用的本地素材，输出放在独立目录。下面仅生成场景报告，跳过片段和关键帧导出。

```bash
uv --project engine run --locked python engine/shot_split_pyscenedetect.py sample.mp4 --smart-split --no-split --no-keyframes -o outputs/check-smart
uv --project engine run --locked python engine/shot_split_pyscenedetect.py sample.mp4 --threshold 26 --min-scene-len 0.3 --no-split --no-keyframes -o outputs/check-fine
```

比较两份 `scenes.csv` 的 `start`、`end` 和 `duration`，逐个回看有差异的时间点。智能模式日志会打印候选点数量、保留数量、忽略数量和实际阈值。报告模式不能验证编码、音画同步或边界去重。

用流水线复查最终 MP4，并保留开发者报告：

```bash
uv --project engine run --locked python engine/run_pipeline.py --input sample.mp4 --output-root outputs/check-export --split-only --smart-split --developer-mode --quality quality
```

| 现象 | 先查什么 |
| --- | --- |
| 讲解被动作打断 | 确认实际启用了智能推荐，检查候选点两侧背景和遮挡 |
| 产品特写丢失 | 对比精细模式，排查不足 1 秒的特写、场景误合并或额外开启的短片段合并 |
| 报告时间正确，片尾串入下一镜头 | 使用精确导出，关闭边界去重，对照原片切点前一帧与后一帧 |
| 文件已切出，混剪却未使用 | 检查混剪的最短素材时长、尾片过滤及来源约束 |
| 脚本有效，桌面端没有变化 | 检查日志中实际启动的引擎，按[开发指南](CONTRIBUTING.md)重新构建本机 sidecar |

修改算法后运行 [边界回归测试](../engine/tests/test_cut_boundaries.py)，再按[安装包验收要求](CONTRIBUTING.md#安装包验收)用真实素材检查切点。不要把原片、带客户画面的截图或包含绝对路径的报告提交到仓库。
