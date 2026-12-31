#!/bin/bash
set -euo pipefail
if [[ $# -ne 2 || "$2" != *.app || ! -f "$1/web/index.html" || ! -f "$1/scripts/desktop.py" ]]; then
  printf 'Usage: bash %s <resources> <output.app>\n' "$0" >&2
  exit 2
fi
source_dir="$(cd "$(dirname "$0")" && pwd)"
resources="$(cd "$1" && pwd)"
mkdir -p "$(dirname "$2")"
target="$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"
if [[ "$target" == "$resources"/* ]]; then
  echo "应用程序不能输出到资源目录中" >&2
  exit 1
fi
if [[ -e "$target" && ! -f "$target/Contents/MacOS/CreditDesk" ]]; then
  echo "输出目录已被其他文件占用" >&2
  exit 1
fi
app="$(mktemp -d "$source_dir/stage.XXXXXXXX")/CreditDesk.app"
mkdir -p "$app/Contents/MacOS" "$source_dir/SwiftModuleCache"
ditto --noextattr --norsrc "$resources" "$app/Contents/Resources"
flags=(-target arm64-apple-macosx13.0 -swift-version 5 -module-cache-path "$source_dir/SwiftModuleCache" -framework Cocoa -framework WebKit)
ident="cn.local.creditworkbench"
if [[ "${TEST_MODE:-0}" == 1 ]]; then
  flags+=(-D TEST_MODE)
  ident="$ident.preview"
else
  flags+=(-O)
fi
/usr/bin/xcrun swiftc "${flags[@]}" "$source_dir/main.swift" -o "$app/Contents/MacOS/CreditDesk"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>CreditDesk</string>
<key>CFBundleIdentifier</key><string>$ident</string>
<key>CFBundleName</key><string>授信报告与反馈</string>
<key>CFBundleDisplayName</key><string>授信报告与反馈</string>
<key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
<key>CFBundleLocalizations</key><array><string>zh_CN</string></array>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.2</string>
<key>CFBundleVersion</key><string>3</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSPrincipalClass</key><string>NSApplication</string>
<key>NSQuitAlwaysKeepsWindows</key><false/>
<key>NSHumanReadableCopyright</key><string>授信报告与反馈</string>
</dict></plist>
PLIST
if [[ -f "$app/Contents/Resources/AppIcon.icns" ]]; then
  plutil -insert CFBundleIconFile -string AppIcon.icns "$app/Contents/Info.plist"
fi
plutil -lint "$app/Contents/Info.plist"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict --verbose "$app"
if [[ -e "$target" ]]; then
  saved="$(mktemp -d "$source_dir/previous.XXXXXXXX")"
  mv "$target" "$saved/"
fi
mv "$app" "$target"
rmdir "$(dirname "$app")"
echo "$target"
