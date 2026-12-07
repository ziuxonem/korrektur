#!/bin/bash
# Builds a universal (Apple silicon + Intel) Korrektur.app for a GitHub release and zips it to
# .build/dist/Korrektur-<version>.zip. The version comes from Resources/Info.plist.
# The app is signed ad hoc.
set -euo pipefail
cd "$(dirname "$0")/.."
CACHE="$HOME/may/app/swift-module-cache"
VERSION=$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" Resources/Info.plist)
python3 server/test_marks.py

for arch in arm64 x86_64; do
    swift build -c release --triple "$arch-apple-macosx13.0" -Xswiftc -module-cache-path -Xswiftc "$CACHE"
done

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/Korrektur.app"
lipo -create .build/arm64-apple-macosx/release/Korrektur .build/x86_64-apple-macosx/release/Korrektur \
     -output "$STAGE/Korrektur"
scripts/bundle.sh "$APP" "$STAGE/Korrektur"
codesign --force --sign - "$APP"

mkdir -p .build/dist
ZIP=".build/dist/Korrektur-$VERSION.zip"
rm -f "$ZIP"
ditto -c -k --norsrc --noextattr --noacl --keepParent "$APP" "$ZIP"
echo "Built $ZIP ($(lipo -archs "$APP/Contents/MacOS/Korrektur"))"
