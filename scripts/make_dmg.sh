#!/usr/bin/env bash
# Creates dist/sudoAI.dmg: open it and drag sudoAI into Applications.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/app.noindex/sudoAI.app"  # .noindex: Spotlight skips it, so only /Applications shows up
[[ -d "$APP" ]] || { echo "error: build it first with scripts/build_app.sh" >&2; exit 1; }
STAGE="$(mktemp -d)"
ditto "$APP" "$STAGE/sudoAI.app"
ln -s /Applications "$STAGE/Applications"
rm -f "$ROOT/dist/sudoAI.dmg"
hdiutil create -volname "sudoAI" -srcfolder "$STAGE" -ov -format UDZO "$ROOT/dist/sudoAI.dmg" -quiet
rm -rf "$STAGE"
du -h "$ROOT/dist/sudoAI.dmg" | awk '{print "==> Built " $2 " (" $1 ")"}'
