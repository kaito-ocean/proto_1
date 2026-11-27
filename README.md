# sudoAI — Personal AI Productivity Assistant

A local-first Mac app: AI assistant (Ollama), dashboard, tasks, schedule, school,
notes, habits, goals, and Notion sync. Your data stays in a local SQLite file; AI
runs on your Mac.

Status: **Phase 2 (architecture) done.** See [CHECKLIST.md](CHECKLIST.md) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements
- macOS on Apple Silicon
- [Ollama](https://ollama.com) running, with a chat model that supports tools (tested: `qwen3.5:9b`)
- For development only: Xcode, [uv](https://docs.astral.sh/uv/), Node.js 20+

## Development
```bash
cd backend
cp .env.example .env
uv sync
uv run pytest
```
(Running the server, web UI, and Mac app is added in Phase 3.)

## Acceptance tests for the packaged app
1. Launch without starting Python manually · 2. Backend starts automatically ·
3. AI chat works · 4. Quit and reopen · 5. Conversations/tasks persist ·
6. Ollama down is handled · 7. No orphaned backend after quit ·
8. Packaged .app works outside Xcode · 9. Works from /Applications
