#!/bin/bash
# Builds Korrektur, installs it to /Applications (quitting the running copy) and launches it.
# If the background server is on, it restarts on the new files.
set -euo pipefail
cd "$(dirname "$0")"
python3 server/test_marks.py >/dev/null 2>&1 || { python3 server/test_marks.py; exit 1; }
swift build -c release -Xswiftc -module-cache-path -Xswiftc "$HOME/may/app/swift-module-cache"

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/Korrektur.app"
scripts/bundle.sh "$APP" .build/release/Korrektur
codesign --force --sign - "$APP"

osascript -e 'quit app "Korrektur"' >/dev/null 2>&1 || true
for _ in 1 2 3 4 5 6 7 8 9 10; do pgrep -x Korrektur >/dev/null || break; sleep 0.5; done
pkill -x Korrektur 2>/dev/null || true
rm -rf /Applications/Korrektur.app
cp -R "$APP" /Applications/Korrektur.app
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f /Applications/Korrektur.app >/dev/null 2>&1 || true
echo "Installed /Applications/Korrektur.app"

# the background server runs the Python files from the app: restart it on the new ones
if [ -f "$HOME/Library/LaunchAgents/local.korrektur.server.plist" ]; then
    launchctl kickstart -k "gui/$(id -u)/local.korrektur.server" >/dev/null 2>&1 && echo "Restarted the background server"
fi
open /Applications/Korrektur.app
