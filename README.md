# sudoAI — Personal AI Productivity Assistant

A local-first Mac app: AI assistant (Ollama), dashboard, tasks, schedule, school,
notes, habits, goals, and Notion sync. Your data stays in a local SQLite file; AI
runs on your Mac.

Status: **Phase 3 in progress — backend MVP done, SwiftUI app next.** See [CHECKLIST.md](CHECKLIST.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements
- macOS on Apple Silicon
- [Ollama](https://ollama.com) running, with a chat model that supports tools (tested: `qwen3.5:9b`)
- For development only: Xcode, [uv](https://docs.astral.sh/uv/)

## Development
```bash
cd backend
cp .env.example .env
uv sync
uv run pytest                 # 14 tests, no Ollama needed (uses a fake model)
SUDOAI_DEV=1 uv run uvicorn --factory app.main:create_app --port 8765 --reload
```
With `SUDOAI_DEV=1`, interactive API docs are at http://127.0.0.1:8765/docs.
Without `SUDOAI_AUTH_TOKEN` set, auth is off (development only); the Mac app always sets it.

## Acceptance tests for the packaged app
1. Launch without starting Python manually · 2. Backend starts automatically ·
3. AI chat works · 4. Quit and reopen · 5. Conversations/tasks persist ·
6. Ollama down is handled · 7. No orphaned backend after quit ·
8. Packaged .app works outside Xcode · 9. Works from /Applications
