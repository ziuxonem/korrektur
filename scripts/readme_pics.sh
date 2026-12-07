#!/bin/bash
# Retakes the README pictures (pics/desktop.webp, pics/phone.webp) from examples/demo.tex.
# Runs its own server on port 8790 with an empty home folder, so no recent papers or
# author of yours show up, and takes the shots offscreen (scripts/screenshot.swift).
# Needs cwebp (brew install webp).
set -euo pipefail
cd "$(dirname "$0")/.."
W=$(mktemp -d)
mkdir -p "$W/home"
HOME="$W/home" python3 -u server/korrektur.py --port 8790 --no-open --root "$PWD/examples" > "$W/server.log" 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null; rm -rf "$W"' EXIT
for _ in $(seq 40); do curl -s -o /dev/null http://127.0.0.1:8790/ && break; sleep 0.25; done
curl -s -X POST -H 'Content-Type: application/json' -d '{"id":"MB","name":"Mara Berg"}' http://127.0.0.1:8790/api/author >/dev/null
URL=$(curl -s -o /dev/null -w "%{redirect_url}" "http://127.0.0.1:8790/open?path=$PWD/examples/demo.tex")
sleep 3   # first build

# desktop: the accept/reject menu open on the change in the abstract
swift scripts/screenshot.swift "$URL" "$W/desktop.png" 1280 860 --js \
  "var t=[...document.querySelectorAll('main ins')].find(x=>/four/.test(x.textContent)); t.click(); 1"
# phone: the model, the results and the figure (the toolbar made opaque: snapshots don't blur)
swift scripts/screenshot.swift "$URL" "$W/phone.png" 390 844 --phone --js \
  "var bar=document.querySelector('#bar'); bar.style.backdropFilter='none'; bar.style.background=getComputedStyle(document.body).backgroundColor;
   var h=[...document.querySelectorAll('main h2,main h3,main h4,main h5,main h6')].find(x=>/Model\s*$/.test(x.textContent));
   window.scrollTo(0, h.getBoundingClientRect().top + scrollY - 84); 1"

mkdir -p pics
cwebp -quiet -q 88 "$W/desktop.png" -o pics/desktop.webp
cwebp -quiet -q 88 "$W/phone.png" -o pics/phone.webp
ls -la pics/desktop.webp pics/phone.webp
