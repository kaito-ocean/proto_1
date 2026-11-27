#!/usr/bin/env bash
# Copies dist/app.noindex/sudoAI.app into /Applications (replacing an older copy, including one named PersonalAssistant).
# Your data lives in ~/Library/Application Support/sudoAI and is NOT touched by installing or updating.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/app.noindex/sudoAI.app"  # .noindex: Spotlight skips it, so only /Applications shows up
DEST="/Applications/sudoAI.app"
OLD="/Applications/PersonalAssistant.app"  # the app's name before v1.0
[[ -d "$APP" ]] || { echo "error: build it first with scripts/build_app.sh" >&2; exit 1; }
if pgrep -f "(sudoAI|PersonalAssistant).app/Contents/MacOS/" >/dev/null; then
  echo "==> Quitting the running app"
  osascript -e 'tell application id "local.sudoai.PersonalAssistant" to quit' || true
  for _ in $(seq 1 40); do pgrep -f "(sudoAI|PersonalAssistant).app/Contents/MacOS/" >/dev/null || break; sleep 0.25; done
fi
rm -rf "$DEST"
[[ -d "$OLD" ]] && { rm -rf "$OLD"; echo "==> Removed the old PersonalAssistant.app"; }
ditto "$APP" "$DEST"
echo "==> Installed $DEST"
