# 第三方组件与发布核对

按文末的[复核步骤](#复核方式)可在本地生成 Windows x64 依赖清单 `docs/dependencies-windows.md`。清单列出 npm 锁文件、Windows 目标的 Cargo 依赖和 Python 3.12 构建环境声明的许可证。清单包含开发工具和可选包，最终分发范围应以解包后的安装程序为准。

## 随应用分发的组件

| 组件 | 当前记录 | 发布前检查 |
| --- | --- | --- |
| Windows FFmpeg、FFprobe | [Gyan 8.1.1 essentials](https://github.com/GyanD/codexffmpeg/releases/tag/8.1.1)，本地两个程序的 `-L` 均声明 GPL-3.0-or-later | 保留版权、许可全文、构建参数和对应源码的获取方式，核对所含第三方库及构建脚本 |
| macOS FFmpeg、FFprobe | [MotionHarness 1.0.0](https://www.npmjs.com/package/@motionharness/media-darwin-arm64/v/1.0.0)，arm64 9.0.2，GPL-2.0-or-later | 安装包随附 licenses/media 下的许可、构建记录、重建脚本和源码 |
| Python 引擎 | CPython、PyInstaller、PySceneDetect、OpenCV、NumPy 等 | 核对解释器许可、PyInstaller 引导程序例外和随 wheel 分发的动态库。保留 cv2 的 LICENSE.txt 与 LICENSE-3RD-PARTY.txt |
| 桌面端 | Tauri、Rust crates、前端依赖 | 核对实际链接和打包组件的版权声明、许可全文及 NOTICE 文件 |

## PySceneDetect

视频引擎使用 [PySceneDetect 0.7.4](https://pypi.org/project/scenedetect/0.7.4/)。以下为该版本随附的 BSD-3-Clause 许可全文。

```text
BSD 3-Clause License

Copyright (C) 2014, Brandon Castellano

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## 复核方式

在 Windows 项目根目录使用与打包相同的锁文件，同步专用虚拟环境后重新生成清单。

```powershell
uv --project engine sync --locked --python 3.12
uv --project engine run --locked --python 3.12 python scripts/license_inventory.py
tools/ffmpeg/bin/ffmpeg.exe -L
tools/ffmpeg/bin/ffprobe.exe -L
tools/ffmpeg/bin/ffmpeg.exe -buildconf
```

本文件是发布审查记录。实际安装包的许可文本、版权声明和对应源码仍需逐项核对并随发布提供。项目自有源码采用 MIT 协议，见 [LICENSE](../LICENSE)。
