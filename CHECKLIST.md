# Development checklist

Legend: [x] done & tested · [ ] not started · [~] in progress

## Phase 1 – Environment
- [x] Inspect tools (Python 3.13, uv, git, Xcode 27.2, Swift 6.4, Homebrew)
- [x] Ollama 0.40.18 running; model `qwen3.5:9b` installed
- [x] Verified native tool calling via Ollama (~25 tok/s on M5 / 16 GB)
- [ ] Install Node.js (needed for the web UI) — `brew install node`

## Phase 2 – Architecture
- [x] Project structure, git repo
- [x] Architecture doc (`docs/ARCHITECTURE.md`)
- [x] Database models + tests (`backend/app/db/models.py`)
- [x] API endpoint design, AI tool design, Notion plan, risk list
- [ ] Confirm UI approach (SwiftUI shell + web UI)

## Phase 3 – MVP
- [ ] Backend: config, DB session, /health, auth token, tasks API
- [ ] Ollama provider + model list/status
- [ ] Chat API with streaming + conversation CRUD
- [ ] Web UI: layout, sidebar, theme, dashboard, chat, tasks
- [ ] SwiftUI shell + BackendManager (dev mode)

## Phase 4 – Productivity
- [ ] Schedule (day/week, conflicts) · [ ] School (courses, assignments, exams)
- [ ] Notes (Markdown, search) · [ ] Habits (streaks, calendar, charts) · [ ] Goals

## Phase 5 – Notion
- [ ] Token storage (Keychain/env) · [ ] Search & page retrieval
- [ ] Database schema + mapping UI · [ ] Push sync with dedupe

## Phase 6 – AI capabilities
- [ ] Tool registry + confirm/reject flow · [ ] Context builder
- [ ] Tasks/schedule/habits via chat · [ ] Summaries, flashcards, study guides
- [ ] Memories (propose, review, edit, delete)

## Phase 7 – Polish & packaging
- [ ] Notifications · [ ] Analytics · [ ] Error handling pass · [ ] Docs
- [ ] PyInstaller backend · [ ] Release .app · [ ] DMG
- [ ] Acceptance tests 1–9 (see README) run on the packaged app
