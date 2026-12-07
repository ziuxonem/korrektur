#!/bin/bash
# Assembles Korrektur.app from a built binary: scripts/bundle.sh <dest.app> <binary>
# (used by build.sh and release.sh)
set -euo pipefail
cd "$(dirname "$0")/.."
APP="$1"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/server"
cp "$2" "$APP/Contents/MacOS/Korrektur"
cp Resources/Info.plist "$APP/Contents/Info.plist"
cp Resources/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
cp server/korrektur.py server/build.py server/marks.py server/app.js server/template.html server/home.html \
   "$APP/Contents/Resources/server/"
cp -R server/icons "$APP/Contents/Resources/server/icons"
