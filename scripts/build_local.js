import { spawnSync } from "node:child_process";

const platform = `${process.platform}-${process.arch}`;
const steps = {
  "darwin-arm64": ["build:engine:mac-arm64", "tauri:build:mac-arm64"],
  "win32-x64": ["release:windows:local"],
}[platform];

if (!steps) {
  console.error(`当前 Node.js 平台为 ${platform}，本地打包仅支持 macOS ARM64 和 Windows x64。`);
  process.exit(1);
}

for (const step of steps) {
  const result = spawnSync(process.execPath, [process.env.npm_execpath, "run", step], {
    stdio: "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}
