#!/usr/bin/env bash
# Copies dist/PersonalAssistant.app into /Applications (replacing an older copy).
# Your data lives in ~/Library/Application Support/sudoAI and is NOT touched by installing or updating.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/PersonalAssistant.app"
DEST="/Applications/PersonalAssistant.app"
[[ -d "$APP" ]] || { echo "error: build it first with scripts/build_app.sh" >&2; exit 1; }
if pgrep -f "PersonalAssistant.app/Contents/MacOS/PersonalAssistant" >/dev/null; then
  echo "==> Quitting the running app"
  osascript -e 'tell application id "local.sudoai.PersonalAssistant" to quit' || true
  for _ in $(seq 1 40); do pgrep -f "PersonalAssistant.app/Contents/MacOS/PersonalAssistant" >/dev/null || break; sleep 0.25; done
fi
rm -rf "$DEST"
ditto "$APP" "$DEST"
echo "==> Installed $DEST"
