#!/usr/bin/env bash
set -euo pipefail
branch=$(git branch --show-current)
test -n "$branch" || { echo "请先切换到已推送的分支" >&2; exit 1; }
url=$(gh workflow run release.yml --ref "$branch")
echo "$url"
if [[ ! "$url" =~ /actions/runs/([0-9]+) ]]; then
  echo "已触发构建，但未获取运行链接。请在 Actions 中查看 Desktop Release。" >&2
  exit 1
fi
run_id=${BASH_REMATCH[1]}
gh run watch "$run_id" --exit-status --interval 30
mkdir -p release
gh run download "$run_id" -n windows-installer -D release/
if [[ ${1:-} != windows ]]; then
  gh run download "$run_id" -n macos-installer -D release/
fi
echo "安装包已下载至 release/"
