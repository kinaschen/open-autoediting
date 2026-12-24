#!/usr/bin/env bash
# Windows 打包：触发 GitHub Action → 等待完成 → 下载到 release/
set -e

echo "▶ 触发 Windows 构建..."
gh workflow run build-windows.yml

# 等几秒让 run 出现在列表里
sleep 6
RUN_ID=$(gh run list --workflow=build-windows.yml --limit=1 --json databaseId --jq '.[0].databaseId')
echo "  Run ID: $RUN_ID"
echo "  $(gh run view "$RUN_ID" --json url --jq .url)"

echo "▶ 等待构建完成（约 7-10 分钟）..."
gh run watch "$RUN_ID" --interval 30

CONCLUSION=$(gh run view "$RUN_ID" --json conclusion --jq '.conclusion')
if [ "$CONCLUSION" != "success" ]; then
  echo "✗ 构建失败，状态: $CONCLUSION"
  exit 1
fi

echo "▶ 下载安装包..."
mkdir -p release
VERSION=$(node -p "require('./package.json').version")
gh release download "v$VERSION" --pattern "混剪工具箱_${VERSION}_x64-setup.exe" --dir release/ --clobber

echo "✓ 完成"
ls release/混剪工具箱_*_x64-setup.exe
