#!/usr/bin/env bash
# Removes build output and caches (about 500 MB). Everything here is recreated by the build scripts.
# Never touches your data (~/Library/Application Support/sudoAI), the installed app, or backend/.venv.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
before=$(du -sk . | cut -f1)
rm -rf macos/.build backend/build backend/dist dist backend/.pytest_cache
find backend -name __pycache__ -not -path "*/.venv/*" -prune -exec rm -rf {} +
after=$(du -sk . | cut -f1)
echo "==> Removed $(( (before - after) / 1024 )) MB of build output (next build takes a minute or two longer)"
