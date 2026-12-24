# 参与混剪工具箱

请用 GitHub Issues 描述问题，附上系统、应用版本、操作步骤、编码器和实际结果。分享日志前请删去本地路径、客户信息和凭据。请勿公开团队素材，可使用合成视频复现。

每个 PR 尽量只处理一个问题。开发环境见 [README](README.md)。修改界面后运行 `npm run lint`、`npm run build` 和 `npm run test:ui`。修改引擎后在 engine 目录运行 `uv run python -m unittest discover -s tests`。修改桌面端后在仓库根目录运行 `cargo test --manifest-path src-tauri/Cargo.toml`。

说明实际测试的平台和未验证项。请勿提交安装包、个人配置或凭据。新增运行时依赖时更新第三方组件清单。
