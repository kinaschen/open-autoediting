#!/usr/bin/env bash
# 把已生成的 DMG 里的 .app 注入中文本地化标记，修复 Finder / file picker 显示英文
set -e

VERSION=$(node -p "require('./package.json').version")
SRC_DMG="src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/open-autoediting_${VERSION}_aarch64.dmg"
OUT_DMG="release/open-autoediting_${VERSION}_aarch64.dmg"
RW_DMG="/tmp/autoediting_rw.dmg"
MNT="/tmp/autoediting_mnt"

mkdir -p release

# 转成可写格式
hdiutil convert "$SRC_DMG" -format UDRW -o "$RW_DMG" -ov -quiet

# 挂载
mkdir -p "$MNT"
hdiutil attach "$RW_DMG" -mountpoint "$MNT" -quiet

APP="$MNT/open-autoediting.app"

# 注入简体中文 lproj（macOS 文件选择器依赖这个目录判断语言支持）
mkdir -p "$APP/Contents/Resources/zh-Hans.lproj"

PLIST="$APP/Contents/Info.plist"

# 声明支持的语言列表，文件选择器会对照用户系统语言从这里选
/usr/libexec/PlistBuddy -c "Delete :CFBundleLocalizations" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleLocalizations array" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :CFBundleLocalizations:0 string zh_CN" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :CFBundleLocalizations:1 string zh-Hans" "$PLIST"

# 开发区域改为中文，让 macOS 优先匹配中文资源
/usr/libexec/PlistBuddy -c "Set :CFBundleDevelopmentRegion zh_CN" "$PLIST"

# 卸载
hdiutil detach "$MNT" -quiet

# 重新压缩为最终 DMG
hdiutil convert "$RW_DMG" -format UDZO -o "$OUT_DMG" -ov -quiet

rm -f "$RW_DMG"
echo "Done → $OUT_DMG"
