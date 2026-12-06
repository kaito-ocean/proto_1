#!/usr/bin/env bash
# Creates dist/proto_1.dmg: open it and drag proto_1 into Applications.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/app.noindex/proto_1.app"  # .noindex: Spotlight skips it, so only /Applications shows up
[[ -d "$APP" ]] || { echo "error: build it first with scripts/build_app.sh" >&2; exit 1; }
STAGE="$(mktemp -d)"
ditto "$APP" "$STAGE/proto_1.app"
ln -s /Applications "$STAGE/Applications"
rm -f "$ROOT/dist/proto_1.dmg"
hdiutil create -volname "proto_1" -srcfolder "$STAGE" -ov -format UDZO "$ROOT/dist/proto_1.dmg" -quiet
rm -rf "$STAGE"
du -h "$ROOT/dist/proto_1.dmg" | awk '{print "==> Built " $2 " (" $1 ")"}'
