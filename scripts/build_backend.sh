#!/usr/bin/env bash
# Packages the FastAPI backend into a self-contained folder (no Python install needed) using PyInstaller.
# Output: backend/dist/proto_1-backend/proto_1-backend
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"

echo "==> Running backend tests first"
uv run pytest -q

echo "==> Packaging with PyInstaller (onedir: starts faster and is more reliable than onefile)"
uv run pyinstaller run_backend.py \
  --name proto_1-backend --onedir --noconfirm --clean --log-level WARN \
  --distpath dist --workpath build --specpath build \
  --target-arch arm64 \
  --collect-submodules uvicorn \
  --collect-submodules app \
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all av --collect-all tokenizers \
  --collect-all onnxruntime --collect-submodules huggingface_hub \
  --add-data "$ROOT/backend/app/services/openui/web_prompt.txt:app/services/openui" \
  --add-data "$ROOT/backend/app/services/openui/web_params.json:app/services/openui" \
  --add-data "$ROOT/backend/app/services/openui/dashboard_prompt.txt:app/services/openui" \
  --add-data "$ROOT/backend/app/services/openui/data_tools.json:app/services/openui" \
  --exclude-module pytest --exclude-module tests --exclude-module tkinter

echo "==> Smoke test: start the packaged backend and check /health"
TMP="$(mktemp -d)"
PORT=8799
PROTO_1_DATA_DIR="$TMP" PROTO_1_PORT=$PORT PROTO_1_REMINDERS=0 ./dist/proto_1-backend/proto_1-backend >"$TMP/out.log" 2>&1 &
PID=$!
for _ in $(seq 1 60); do curl -sf "127.0.0.1:$PORT/health" >/dev/null && break; sleep 0.25; done
if curl -sf "127.0.0.1:$PORT/health" | grep -q '"app":"proto_1"'; then
  echo "    healthy"
else
  echo "error: packaged backend didn't start:"; cat "$TMP/out.log"; kill $PID 2>/dev/null; exit 1
fi
kill -TERM $PID; wait $PID 2>/dev/null || true
rm -rf "$TMP"
du -sh dist/proto_1-backend | awk '{print "==> Built backend/dist/proto_1-backend (" $1 ")"}'
