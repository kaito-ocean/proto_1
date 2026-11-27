# sudoAI — Personal AI Productivity Assistant

A local-first Mac app: AI assistant (Ollama), dashboard, tasks, schedule, school,
notes, habits, goals, and Notion sync. Your data stays in a local SQLite file; AI
runs on your Mac.

Status: **Phase 6 done** — the assistant reads your data with tools and proposes changes you confirm. Next: polish, notifications and packaging (Phase 7).

Notion setup: [docs/NOTION_SETUP.md](docs/NOTION_SETUP.md) See [CHECKLIST.md](CHECKLIST.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Using the assistant
Ask in plain language: "What's due this week?", "Plan my day", "I went to the gym", "Summarize my
accounting notes and make 10 flashcards". The assistant looks things up itself. Anything that would
change your data appears as a card with **Confirm** / **Cancel**; nothing changes until you confirm.
Saved preferences are under **Settings → Memory**.

## Tests
```bash
cd backend && uv run pytest     # 61 backend tests (model and Notion are faked)
cd macos && swift test         # 16 Swift tests (incl. decoding real backend JSON)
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

> **macOS Desktop permission (development only):** because this project lives in `~/Desktop`, macOS asks
> whether *PersonalAssistant* may access the Desktop folder the first time each new development build
> starts its backend. Click **Allow**. Running from Xcode avoids this, and the packaged app never needs it
> (it keeps its data in Application Support).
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
