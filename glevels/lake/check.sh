#!/bin/bash
# The lake charter's sensor. Usage: check.sh <viewer dir, or a dir holding viewer/> [gate id]
# Drives the viewer in the pinned Playwright image once per source state (results cached in <viewer>/.lakecheck,
# keyed on a hash of the viewer's sources), then exits for the one gate asked: 0 met, 1 caught, 2 could not run.
# Without a gate id it prints every result and exits 1 if any gate caught something.
# The static gates (decoupled, kit-parts) run on the host with node, no browser.
here="$(cd "$(dirname "$0")" && pwd)"; dir="$1"; gate="$2"
# Accept the viewer dir, a dir holding viewer/, or any file inside the viewer: walk up to the one with lake/lake.js.
[ -d "$dir" ] || dir="$(dirname "$dir")"
[ -f "$dir/viewer/lake/lake.js" ] && dir="$dir/viewer"
while [ "$dir" != "/" ] && [ ! -f "$dir/lake/lake.js" ]; do dir="$(dirname "$dir")"; done
[ -f "$dir/lake/lake.js" ] || { echo "no lake viewer at or above $1"; exit 2; }
dir="$(cd "$dir" && pwd)"
case "$gate" in
  correct.lake.decoupled|correct.lake.kit-parts) exec node "$here/static.mjs" "$dir" "$gate" ;;
esac
command -v docker >/dev/null || { echo "no docker"; exit 2; }
if [ "$gate" = correct.lake.smooth-motion ]; then
  # Every node on screen, sampled through zooms in and out, a regroup and idle drift: no jerk, pop or throw.
  key=$(cd "$dir" && find index.html lake os -type f \( -name '*.js' -o -name '*.html' -o -name '*.css' \) -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
  cache="$dir/.lakecheck"; mkdir -p "$cache"
  if [ "$(cat "$cache/smooth.key" 2>/dev/null)" != "$key" ]; then
    cp "$here/smooth.py" "$cache/smooth.py"; rm -f "$cache/smooth.json"
    docker run --rm -v "$dir":/w -w /w mcr.microsoft.com/playwright/python:v1.58.0-noble bash -c \
      "pip install -q playwright==1.58.0 >/dev/null 2>&1 || exit 2; (python3 -m http.server 8765 >/dev/null 2>&1 &); sleep 1; python3 -u .lakecheck/smooth.py" > "$cache/smooth.log" 2>&1
    [ -f "$cache/smooth.json" ] || { echo "smoothness sensor crashed:"; tail -15 "$cache/smooth.log"; exit 2; }
    echo "$key" > "$cache/smooth.key"
  fi
  exec python3 -c 'import json,sys; r=json.load(open(sys.argv[1]))["correct.lake.smooth-motion"]; print("correct.lake.smooth-motion:", r[0], "-", r[1]); sys.exit(0 if r[0]=="met" else 1)' "$cache/smooth.json"
fi
key=$(cd "$dir" && find index.html lake os -type f \( -name '*.js' -o -name '*.html' -o -name '*.css' \) -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
cache="$dir/.lakecheck"; mkdir -p "$cache"
if [ "$(cat "$cache/key" 2>/dev/null)" != "$key" ]; then
  cp "$here/drive.py" "$cache/drive.py"
  docker run --rm -v "$dir":/w -w /w mcr.microsoft.com/playwright/python:v1.58.0-noble bash -c \
    "pip install -q playwright==1.58.0 >/dev/null 2>&1 || exit 2; (python3 -m http.server 8765 >/dev/null 2>&1 &); sleep 1; python3 .lakecheck/drive.py" > "$cache/run.log" 2>&1
  code=$?; [ $code -eq 2 ] && { tail -5 "$cache/run.log"; exit 2; }
  [ -f "$cache/results.json" ] || { echo "sensor crashed:"; tail -15 "$cache/run.log"; exit 2; }
  echo "$key" > "$cache/key"
fi
exec python3 - "$cache/results.json" "$gate" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); g = sys.argv[2] if len(sys.argv) > 2 else ''
if g:
    if g not in r: print(f"{g}: this sensor does not measure it"); sys.exit(2)
    print(f"{g}: {r[g][0]} - {r[g][1]}"); sys.exit(0 if r[g][0] == 'met' else 1)
for k, (res, note) in sorted(r.items()): print(f"{k}: {res} - {note}")
sys.exit(1 if any(v[0] != 'met' for v in r.values()) else 0)
PY
