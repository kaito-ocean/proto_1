#!/usr/bin/env bash
# Builds proto_1.app into dist/.
#   scripts/build_app.sh --dev      Debug build; runs the backend from this repo with uv (for testing the app bundle)
#   scripts/build_app.sh            Release build; requires the packaged backend in backend/dist/proto_1-backend (Phase 7)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="release"
[[ "${1:-}" == "--dev" ]] && MODE="debug"

APP="$ROOT/dist/app.noindex/proto_1.app"  # .noindex: Spotlight skips it, so only /Applications shows up
rm -rf "$ROOT/dist/PersonalAssistant.app"  # old name (before v1.0)
echo "==> Building Swift app ($MODE)"
swift build --package-path "$ROOT/macos" -c "$MODE"
BIN="$(swift build --package-path "$ROOT/macos" -c "$MODE" --show-bin-path)/PersonalAssistant"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/proto_1"
# OCR helper for the backend (Apple Vision; reads photos of notes and scanned PDFs)
cp "$(dirname "$BIN")/Proto1Helper" "$APP/Contents/Resources/proto_1-helper"
cp "$ROOT/macos/Info.plist" "$APP/Contents/Info.plist"
cp "$ROOT/macos/Resources/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"

# The React web app (OpenUI chat). Built when npm is available; otherwise the last build in web/dist is used.
if command -v npm >/dev/null 2>&1; then
  echo "==> Building web app"
  (cd "$ROOT/web" && npm ci --silent && npm run build --silent)
fi
if [[ -f "$ROOT/web/dist/index.html" ]]; then
  cp -R "$ROOT/web/dist" "$APP/Contents/Resources/web"
else
  echo "warning: web/dist not built; the Chat page will say so" >&2
fi

if [[ "$MODE" == "release" ]]; then
  BACKEND="$ROOT/backend/dist/proto_1-backend"
  if [[ ! -x "$BACKEND/proto_1-backend" ]]; then
    echo "error: packaged backend not found at $BACKEND (run scripts/build_backend.sh first)" >&2
    exit 1
  fi
  cp -R "$BACKEND" "$APP/Contents/Resources/backend"
fi

# Signing, best first:
# 1. An Apple Development certificate (free with an Apple ID in Xcode). It carries a Team ID, which is what lets
#    macOS keep Keychain "Always Allow" across updates.
# 2. The self-signed "proto_1 Local Signing" certificate (see README): stable identity, but macOS may still ask
#    for Keychain access after updates.
# 3. Ad-hoc: works, but each rebuild asks for Keychain access again.
# Override with PROTO_1_SIGN_IDENTITY="<certificate SHA-1 or name>".
IDS=$(security find-identity -p codesigning 2>/dev/null)
HASH="${PROTO_1_SIGN_IDENTITY:-}"
NAME="$HASH"
if [[ -z "$HASH" ]]; then
  HASH=$(security find-identity -v -p codesigning 2>/dev/null | awk '/"Apple Development: / {print $2; exit}')
  NAME="Apple Development"
fi
if [[ -z "$HASH" ]]; then
  HASH=$(echo "$IDS" | awk '/"proto_1 Local Signing"/ {print $2; exit}')
  NAME="proto_1 Local Signing"
fi
if [[ -n "$HASH" ]]; then
  codesign --force --deep --sign "$HASH" "$APP"
  echo "==> Signed with $NAME ($(codesign -dv "$APP" 2>&1 | awk -F= '/^TeamIdentifier/ {print "team " $2}'))"
else
  codesign --force --deep --sign - "$APP"
  echo "==> Signed ad-hoc (see README: Stop Keychain prompts after updates)"
fi
echo "==> Built $APP"
