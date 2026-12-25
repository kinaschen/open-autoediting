#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Pin the archive including the corresponding sources and license notices.
package="@motionharness/media-darwin-arm64@1.0.0"
digest="f5botKkg/ilZmOr6KX/wLokentLs0hA42sI/SXddYuCHSWUmwabOOTsWvUXNX8l/Xr+6ylXlznrt0BJzeD2aOA=="
bin=tools/ffmpeg/bin
licenses=sidecars/aarch64-apple-darwin/licenses
mkdir -p "$bin" "$licenses"
work=$(mktemp -d "$bin/.setup.XXXXXX")
trap 'rm -rf "$work"' EXIT

archive=$(npm pack "$package" --ignore-scripts --prefer-offline --silent --pack-destination "$work")
file="$work/$archive"
if [[ "$(openssl dgst -sha512 -binary "$file" | openssl base64 -A)" != "$digest" ]]; then
  echo "FFmpeg package integrity check failed" >&2
  exit 1
fi
tar -xzf "$file" -C "$work" package/media package/licenses/media
for tool in ffmpeg ffprobe; do
  binary="$work/package/media/$tool"
  chmod 755 "$binary"
  lipo -verify_arch arm64 "$binary"
  "$binary" -version >/dev/null
done
cp -R "$work/package/licenses/media" "$licenses/"
for tool in ffmpeg ffprobe; do
  mv -f "$work/package/media/$tool" "$bin/$tool"
done
