# sudoAI — Personal AI Productivity Assistant

A local-first Mac app: AI assistant (Ollama), dashboard, tasks, schedule, school,
notes, habits, goals, and Notion sync. Your data stays in a local SQLite file; AI
runs on your Mac.

Status: **Phase 5 done** — everything from Phase 4 plus Notion (Keychain token, search, import, database mapping, push sync). Next: AI tools (Phase 6).

Notion setup: [docs/NOTION_SETUP.md](docs/NOTION_SETUP.md) See [CHECKLIST.md](CHECKLIST.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tests
```bash
cd backend && uv run pytest     # 39 backend tests (Notion is faked, no account needed)
cd macos && swift test         # 14 Swift tests (incl. decoding real backend JSON)
```

## Requirements
- macOS on Apple Silicon
- [Ollama](https://ollama.com) running, with a chat model that supports tools (tested: `qwen3.5:9b`)
- For development only: Xcode, [uv](https://docs.astral.sh/uv/)

## Run the app (development)
One-time setup:
```bash
cd ~/Desktop/sudoAI/backend && uv sync
```
Then either:
- **Xcode:** File → Open → `macos/Package.swift`, choose the *PersonalAssistant* scheme, press ⌘R.
- **App bundle:** `scripts/build_app.sh --dev`, then open `dist/PersonalAssistant.app`.

The app starts the backend itself (with hot reload) and stops it when you quit — no Terminal needed.
Development data lives in `backend/data/` (database + `logs/`).

## Backend only
```bash
cd backend
cp .env.example .env
uv sync
uv run pytest                 # no Ollama needed (uses a fake model)
SUDOAI_DEV=1 uv run uvicorn --factory app.main:create_app --port 8765 --reload
```
With `SUDOAI_DEV=1`, interactive API docs are at http://127.0.0.1:8765/docs.
Without `SUDOAI_AUTH_TOKEN` set, auth is off (development only); the Mac app always sets it.

## Acceptance tests for the packaged app
1. Launch without starting Python manually · 2. Backend starts automatically ·
3. AI chat works · 4. Quit and reopen · 5. Conversations/tasks persist ·
6. Ollama down is handled · 7. No orphaned backend after quit ·
8. Packaged .app works outside Xcode · 9. Works from /Applications
