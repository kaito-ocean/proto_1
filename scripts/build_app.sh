#!/usr/bin/env bash
# Builds sudoAI.app into dist/.
#   scripts/build_app.sh --dev      Debug build; runs the backend from this repo with uv (for testing the app bundle)
#   scripts/build_app.sh            Release build; requires the packaged backend in backend/dist/sudoai-backend (Phase 7)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="release"
[[ "${1:-}" == "--dev" ]] && MODE="debug"

APP="$ROOT/dist/sudoAI.app"
rm -rf "$ROOT/dist/PersonalAssistant.app"  # old name (before v1.0)
echo "==> Building Swift app ($MODE)"
swift build --package-path "$ROOT/macos" -c "$MODE"
BIN="$(swift build --package-path "$ROOT/macos" -c "$MODE" --show-bin-path)/PersonalAssistant"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/sudoAI"
cp "$ROOT/macos/Info.plist" "$APP/Contents/Info.plist"
cp "$ROOT/macos/Resources/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"

if [[ "$MODE" == "release" ]]; then
  BACKEND="$ROOT/backend/dist/sudoai-backend"
  if [[ ! -x "$BACKEND/sudoai-backend" ]]; then
    echo "error: packaged backend not found at $BACKEND (run scripts/build_backend.sh first)" >&2
    exit 1
  fi
  cp -R "$BACKEND" "$APP/Contents/Resources/backend"
fi

# Signing. A stable self-signed certificate named "sudoAI Local Signing" (see README) keeps the app's identity
# the same across rebuilds, so macOS doesn't ask again for Keychain access after every update.
# Without it, fall back to an ad-hoc signature (works, but each rebuild triggers Keychain "Allow" prompts).
IDENTITY="sudoAI Local Signing"
# A self-signed certificate isn't "trusted" by macOS (no -v here); codesign still uses it and the identity stays stable.
HASH=$(security find-identity -p codesigning 2>/dev/null | awk -v id="\"$IDENTITY\"" 'index($0, id) {print $2; exit}')
if [[ -n "$HASH" ]]; then
  codesign --force --deep --sign "$HASH" "$APP"
  echo "==> Signed with '$IDENTITY'"
else
  codesign --force --deep --sign - "$APP"
  echo "==> Signed ad-hoc (create the '$IDENTITY' certificate to avoid Keychain prompts after updates)"
fi
echo "==> Built $APP"
