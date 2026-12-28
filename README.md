# open-autoediting · 混剪工具箱

把长视频拆成镜头，或把多段素材批量组合成短视频。视频在本机处理，安装后可以离线使用，无需 API 密钥。

[下载最新版](https://github.com/kinaschen/open-autoediting/releases/latest) · [使用指南](docs/user-guide.md) · [反馈问题](https://github.com/kinaschen/open-autoediting/issues)

![混剪工具箱的切片工作区](docs/workspace.png)

## 下载安装

在[发布页](https://github.com/kinaschen/open-autoediting/releases/latest)的 **Assets** 中选择安装包。以 `.sha256` 结尾的文件用于校验下载内容。

| 系统 | 文件名后缀 | 安装方式 |
| --- | --- | --- |
| Windows x64 | `_x64-setup.exe` | 双击运行安装程序 |
| Apple 芯片 Mac | `_aarch64.dmg` | 打开磁盘映像，将应用拖入“应用程序” |

安装包已包含 Python 视频引擎、FFmpeg 和 FFprobe。遇到安装问题，请查看[安装说明](docs/user-guide.md#2-安装软件)。

## 选择处理模式

| 想做什么 | 选择 | 输出 |
| --- | --- | --- |
| 把长视频拆成独立镜头 | 切片 | 按场景分开的 MP4 片段，支持无音轨视频 |
| 从多条视频中挑选片段，批量生成短视频 | 混剪 | 1080 × 1920 竖屏视频，横屏素材等比缩放后补边 |
| 用不同的开头、中间和结尾组合多个版本 | 裂变 | 按素材组合生成的竖屏或横屏视频 |

已有切好的片段？直接用[裂变模式](docs/user-guide.md#8-裂变模式)。例如准备 2 个开头、3 个中间片段和 2 个结尾，每条选 1 个中间片段，最多可生成 12 条视频。

## 第一次生成混剪

1. 打开应用，切换到「混剪」。
2. 拖入多个 MP4 或一个素材文件夹。混剪会扫描子文件夹并跳过重复素材。
3. 选择输出文件夹，先保留默认参数，核对生成数量和时长。
4. 点击「开始混剪」。处理期间保持应用打开，完成后点击「打开文件夹」查看成片。

如果提示可用素材不足，可以缩短目标时长或放宽来源限制。更多设置见[混剪策略](docs/user-guide.md#6-混剪策略)和[常见问题](docs/user-guide.md#10-常见问题)。

## 开发与反馈

- [贡献指南](docs/CONTRIBUTING.md)介绍环境配置、调试命令和测试要求。
- [架构说明](docs/architecture.md)介绍数据流、视频引擎和[切片算法](docs/architecture.md#切片算法与调试)。
- [打包与发布](docs/packaging.md)介绍 Windows 和 macOS 构建步骤。

提交 [Issue](https://github.com/kinaschen/open-autoediting/issues) 时，请附上系统、应用版本、复现步骤和实际结果。分享日志前请移除私人路径和客户信息。

## 版本与许可

更新说明见 [GitHub Releases](https://github.com/kinaschen/open-autoediting/releases)。早期版本的变更见 [0.8.0 及以前的历史记录](https://github.com/kinaschen/open-autoediting/blob/v0.8.0/CHANGELOG.md)。

项目自有源码采用 [MIT 协议](LICENSE)。场景检测使用 [PySceneDetect](https://www.scenedetect.com/)，视频处理使用 [FFmpeg](https://ffmpeg.org/)。随应用分发的组件各有许可，详见[第三方声明](docs/THIRD_PARTY_NOTICES.md)。
