# 切片算法与调试

剪辑人员需要能直接挑选的素材。判断切点时，先确认原片中哪些场景应该独立使用，再看应用是否把它们分开。同一机位的一段讲解，即使中间有跳剪，也可能只需要一个片段。切片数量不能单独衡量效果。

## 选择检测路径

| 桌面设置 | 单视频脚本参数 | 行为 |
| --- | --- | --- |
| 智能推荐（默认） | `--smart-split` | 根据每条视频的节奏选阈值，最小切点间隔 1 秒，检查场景连续性 |
| 精细 | `--threshold 26 --min-scene-len 0.3` | 按画面变化拆分，保留更多短镜头和跳剪 |
| 粗略 | `--threshold 60 --min-scene-len 2` | 提高阈值，拉开切点间隔 |
| 高级设置 → 手动设置切点 | `--threshold N --min-scene-len S` | 使用指定阈值和间隔，退出智能模式 |

选择预设会关闭短片段合并和边界去重。两项后处理都能单独开启，不必退出智能模式。精细和粗略不检查人物场景连续性，因此粗略也可能比智能推荐切得更多。

## 从候选切点到成品

入口为 [shot_split_pyscenedetect.py](../engine/shot_split_pyscenedetect.py)。以下数值对应 0.7.1 的实现。

1. **提取变化分数**。智能模式用 PySceneDetect 计算逐帧内容差异。`local_cuts()` 在约前后各 0.2 秒的窗口中找局部峰值。相邻候选点距离不足时优先保留变化更大的点。
2. **按视频选择阈值**。`smart_cuts()` 先以阈值 32 检测。候选密度达到每秒 0.5 个时沿用结果，达到 0.2 但不足 0.5 时用 40 重算，低于 0.2 时用 50 重算。重算复用分数。最小间隔为向上取整的每秒帧数，单段视频不会被强制按秒切开。
3. **检查是否仍在同一场景**。`scene_boundaries()` 再顺序解码一次，在候选点两侧各采样三帧，缩放到长边 256 像素。`same_take()` 比较整体 Lab 颜色直方图和两侧背景色块，并按需调用 OpenCV 正脸检测。对三对画面的差异取中位数，降低单帧遮挡的影响。采样不足时保留候选点。
4. **合并短片段**。仅在 `merge_shorter_than > 0` 时启用。连续短片段累计达到指定时长后重新分段，末尾不足时并入上一段。程序不会自行提高合并时长。
5. **导出与去重**。[video_tools.py](../engine/video_tools.py) 的 `split_clip()` 在精确导出时将起点提前最多 1 毫秒，补偿时间码取整。归一化输出按 30 fps 限制帧数。开启边界去重后会比较相邻片段的尾帧和首帧，可能裁短前一段。

手动路径由 `detect_scenes_with_fallback()` 负责。固定阈值检测后会在镜头内部补充突出的局部变化。素材足够长且完全没有切点时，才会按条件降低阈值并尝试自适应检测。这条路径不会执行智能模式的场景连续性判断。

**能力边界**。人脸检测只判断画面中是否有脸，不识别身份。相似背景下换人、同一人物换背景、侧脸、遮挡和强特效均可能影响结果。人脸检测资源随 OpenCV 打包，检查 `cv2/data/haarcascade_frontalface_default.xml` 是否存在。无人脸时，配色和背景非常接近的画面仍可能合并。

## 快速比较同一条素材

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
| 脚本有效，桌面端没有变化 | 检查日志中实际启动的引擎，按[开发指南](../CONTRIBUTING.md)重新构建本机 sidecar |

修改算法后运行 [边界回归测试](../engine/tests/test_cut_boundaries.py)，再按[真机测试计划](test-plan.md)用真实素材检查切点。不要把原片、带客户画面的截图或包含绝对路径的报告提交到仓库。
