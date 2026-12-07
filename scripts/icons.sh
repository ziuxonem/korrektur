#!/bin/bash
# Draws the icon (scripts/make_icon.swift) and writes every size the project uses:
# Resources/AppIcon.icns (the Mac app), pics/icon.png (README) and server/icons/ (iPhone/iPad home screen).
set -euo pipefail
cd "$(dirname "$0")/.."
W=$(mktemp -d)
trap 'rm -rf "$W"' EXIT
swift scripts/make_icon.swift "$W/mac.png"
swift scripts/make_icon.swift "$W/ios.png" ios
mkdir -p "$W/AppIcon.iconset" pics server/icons
for s in 16 32 128 256 512; do
    sips -z $s $s "$W/mac.png" --out "$W/AppIcon.iconset/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$W/mac.png" --out "$W/AppIcon.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$W/AppIcon.iconset" -o Resources/AppIcon.icns
sips -z 256 256 "$W/mac.png" --out pics/icon.png >/dev/null
sips -z 180 180 "$W/ios.png" --out server/icons/apple-touch-icon.png >/dev/null
sips -z 192 192 "$W/ios.png" --out server/icons/icon-192.png >/dev/null
sips -z 512 512 "$W/ios.png" --out server/icons/icon-512.png >/dev/null
echo "icons written"
