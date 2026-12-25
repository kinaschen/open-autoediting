#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

bash scripts/setup_ffmpeg_mac.sh
export APPLE_SIGNING_IDENTITY="${APPLE_SIGNING_IDENTITY:--}"
export RUSTC_WRAPPER="${RUSTC_WRAPPER:-$PWD/scripts/mac_rustc.sh}"
tauri build --target aarch64-apple-darwin --config src-tauri/tauri.mac-arm64.conf.json --bundles app --ci
bundle="${CARGO_TARGET_DIR:-src-tauri/target}/aarch64-apple-darwin/release/bundle"
app="$bundle/macos/open-autoediting.app"
codesign --verify --deep --strict "$app"
version=$(node -p "require('./package.json').version")
mkdir -p release
work=$(mktemp -d release/.dmg.XXXXXX)
trap 'rm -rf "$work"' EXIT
mkdir "$work/image"
ditto "$app" "$work/image/open-autoediting.app"
ln -s /Applications "$work/image/Applications"
hdiutil create -volname open-autoediting -srcfolder "$work/image" -format UDZO "$work/install.dmg"
mv -f "$work/install.dmg" "release/open-autoediting_${version}_aarch64.dmg"
