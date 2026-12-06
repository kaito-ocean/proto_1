#!/usr/bin/env bash
# Copies dist/app.noindex/proto_1.app into /Applications (replacing an older copy, including one named PersonalAssistant).
# Your data lives in ~/Library/Application Support/sudoAI and is NOT touched by installing or updating.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/app.noindex/proto_1.app"  # .noindex: Spotlight skips it, so only /Applications shows up
DEST="/Applications/proto_1.app"
OLD="/Applications/PersonalAssistant.app"  # the app's name before v1.0
OLD2="/Applications/sudoAI.app"            # the app's name before it became proto_1 (same data, same app ID)
[[ -d "$APP" ]] || { echo "error: build it first with scripts/build_app.sh" >&2; exit 1; }
if pgrep -f "(proto_1|sudoAI|PersonalAssistant).app/Contents/MacOS/" >/dev/null; then
  echo "==> Quitting the running app"
  osascript -e 'tell application id "local.sudoai.PersonalAssistant" to quit' || true
  for _ in $(seq 1 40); do pgrep -f "(proto_1|sudoAI|PersonalAssistant).app/Contents/MacOS/" >/dev/null || break; sleep 0.25; done
fi
rm -rf "$DEST"
[[ -d "$OLD" ]] && { rm -rf "$OLD"; echo "==> Removed the old PersonalAssistant.app"; }
[[ -d "$OLD2" ]] && { rm -rf "$OLD2"; echo "==> Removed the old sudoAI.app (your data is kept)"; }
ditto "$APP" "$DEST"
echo "==> Installed $DEST"
