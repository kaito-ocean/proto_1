# Development checklist

Legend: [x] done & tested · [ ] not started · [~] in progress

## Phase 1 – Environment
- [x] Inspect tools (Python 3.13, uv, git, Xcode 27.2, Swift 6.4, Homebrew)
- [x] Ollama 0.40.18 running; model `qwen3.5:9b` installed
- [x] Verified native tool calling via Ollama (~25 tok/s on M5 / 16 GB)
- [x] Node.js not needed (native SwiftUI UI chosen)

## Phase 2 – Architecture
- [x] Project structure, git repo
- [x] Architecture doc (`docs/ARCHITECTURE.md`)
- [x] Database models + tests (`backend/app/db/models.py`)
- [x] API endpoint design, AI tool design, Notion plan, risk list
- [x] UI approach: fully native SwiftUI (decided 2026-11-26)

## Phase 3 – MVP
- [x] Backend: config, DB session, /health, auth token, Host check, safe logging
- [x] Tasks API (CRUD, filter, search, sort, computed overdue) — tested
- [x] Ollama provider + model list/status, clear errors (not running / model missing)
- [x] Chat API: SSE streaming, conversation CRUD, auto-title, history — tested live with qwen3.5:9b
- [x] AI & general settings API (no secrets returned)
- [x] Graceful SIGTERM shutdown; self-exit when parent app dies (tested)
- [x] SwiftUI app (Swift Package): sidebar, dashboard (stats, needs-attention, weekly chart, AI status), quick add (tasks)
- [x] Chat UI: streaming, stop, conversations (new/rename/delete), Markdown + code blocks, copy
- [x] Tasks UI: filter (open/today/week/overdue/status), priority filter, search, sort, edit sheet, complete, delete
- [x] Settings UI: Ollama URL/model/temperature/length/context/thinking, test connection, time zone, date format, week start, theme
- [x] BackendManager: auto-start, health check, crash restart (max 3), shared-instance lock, graceful stop — tested
- [x] Lifecycle tests on dev .app: launch, quit (no orphans), reopen + persistence, backend kill -> restart, app force-kill -> backend exits, second instance shares backend
- [ ] Visual check of the UI by you (I can't take screenshots on this Mac)

## Phase 4 – Productivity
- [ ] Dashboard: today's schedule, assignments, habits cards
- [ ] Quick add for notes, habits, events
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
