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
- [x] Schedule: day/week timeline, create/edit/complete/delete events, categories, link to course, class times from courses, overlap highlighting
- [x] School: courses (professor, semester, weekly class times, archive), assignments/exams/quizzes/projects with due dates, priority, materials
- [x] Notes: Markdown edit/preview, autosave, course + lecture, search with match preview
- [x] Habits: daily/weekly, numeric targets, today checklist, streaks (current/longest), 7/30-day rates, 12-week calendar (click to fix past days), 30-day chart
- [x] Goals: target date, progress slider, completed
- [x] Dashboard: today's schedule + free time, habits checklist, upcoming assignments, attention list (backend `/dashboard/today`)
- [x] Quick add (⌘N): task, event, note, habit
- [x] Tests: 25 backend, 10 Swift (incl. decoding real backend responses)
- [ ] Visual check of the new screens by you

## Phase 5 – Notion
- [x] Token: macOS Keychain (Swift) → handed to backend in memory at startup; validated on save; never returned/logged (tested)
- [x] Client: API 2025-09-03 (data sources), ~3 req/s throttle, retries on 429/529/5xx with Retry-After, friendly errors
- [x] Search pages & databases; read page content as Markdown; create pages; rename/append to pages
- [x] Import a Notion page as a local note (Notes → Import from Notion)
- [x] Per-entity database mapping UI with suggestions and type checking (tasks, courses, assignments, notes, goals, habits)
- [x] One-way push sync: create/update, skip unchanged, link same-title pages, no re-creating deleted pages, course relations, note bodies
- [x] Safe startup migration for new columns (keeps existing data)
- [x] Tests: 39 backend (incl. fake Notion server), 14 Swift (incl. Notion response decoding)
- [ ] Live test with your real Notion workspace (needs your new token, entered in Settings)
- [ ] Pull sync (Notion → app) — deliberately not built; import covers one-off copies

## Phase 6 – AI capabilities
- [x] 20 tools (read: tasks, schedule, notes, assignments, habits, daily summary, Notion search/read; write: tasks, events, notes, assignments, habit logs, memories, Notion pages)
- [x] Write tools only propose → confirm card → executed by the app → real result recorded (model can't change data on its own)
- [x] Destructive actions flagged (red Delete button); confirming twice never runs twice; cancelled actions can't be confirmed later
- [x] Context: date + next 7 days spelled out, memories, today snapshot; tool results fed back; history incl. tool outcomes
- [x] Safety net: if the reply promises/claims changes without a tool call, the model is asked once to correct itself
- [x] Tolerant search (word forms, course names); free time only from now, with durations
- [x] Study help: summaries/flashcards/practice questions with "From your notes" vs "Additional explanation"; save as note
- [x] Memory: propose via chat, review/edit/delete/add in Settings → Memory
- [x] Chat UI: tool activity lines, confirm cards, suggestions
- [x] Tests: 61 backend (scripted model), 16 Swift; live runs with qwen3.5:9b for all 6 example requests
- [ ] Known limit: 9B model sometimes miscounts durations in day plans (try Thinking mode in Settings for planning)

## Phase 7 – Polish & packaging
- [x] Reminders: assignments due soon, overdue tasks, upcoming events/classes, habits left today, daily planning — created once (dedupe keys), every minute, configurable in Settings → Reminders
- [x] Notification bell with unread badge; clicking opens the right screen; pluggable channels (desktop notifications later)
- [x] Weekly analytics (tasks, habit days, time by category, trend vs last week) on the dashboard + AI `get_weekly_report`
- [x] Friendlier errors when the backend is briefly unreachable; Desktop-permission hint for dev builds
- [x] App icon
- [x] Backend packaged with PyInstaller (onedir, arm64, 40 MB): no external libraries, runs with an empty environment
- [x] Release .app (47 MB) with bundled backend, data in Application Support, ad-hoc signed
- [x] Installed to /Applications; DMG (26 MB) built and verified
- [x] Acceptance tests on the installed app — 23/23 passed (`scripts/acceptance_test.sh`):
  1. launch without starting Python · 2. backend starts automatically · 3. AI chat works (incl. tool use) ·
  4. quit and reopen · 5. tasks and conversations persist · 6. Ollama failure handled and recovers ·
  7. no orphaned processes (normal quit and force-kill) · 8. packaged app outside Xcode · 9. runs from /Applications
- [ ] Visual review of all screens by you (I can't take screenshots on this Mac)

## v1.0.0 polish
- [x] Time zone, week start and date format apply to every screen (one `AppTime` helper; tested)
- [x] Reminder count: one shared check per minute + after changes (was one per screen switch, 22% of requests)
- [x] Version 1.0.0 in app, backend and installer; About section (versions, model, data folder, logs)
- [x] Settings pinned at sidebar bottom (⌘,); larger send button aligned with the message box
- [x] Fixed hidden text fields in forms (Notion token, memory, search, habit target, room)
- [x] "Your name" setting used by the assistant (sticks immediately, even mid-chat) and the greeting
- [x] Removed unused placeholder code

## v1.1.0 — Google Calendar
- [x] Phase 1: inspection, plan, Google Cloud requirements
- [x] Phase 2: OAuth (Desktop client, PKCE, loopback), Keychain hand-off, auto refresh, reconnect on revoke, disconnect + revoke
- [x] Phase 3: calendar list + incremental sync (sync tokens, 410 recovery, paging, backoff), Calendar Day/Week/Month, colours, all-day row, details
- [x] Phase 4: create / edit / delete (duplicate-safe ids, read-only calendars, this vs series, guests, reminders, repeat), editor UI
- [x] Phase 5: free/busy + scheduling engine (preferences, buffer, blocked times, ranking, DST), Find time UI
- [x] Phase 6: 8 assistant tools with confirm cards; live-tested with qwen3.5:9b and rules fixed from what it got wrong
- [x] Phase 7: week overview combining calendar, tasks, deadlines, habits, goals; checked suggestions; UI sheet
- [x] Phase 8: Scheduling settings UI, outage resilience, 121 backend + 32 Swift tests, docs, packaged and acceptance-tested
- [ ] Phase 9: connect your real Google account and try it in the app (needs the Google Cloud steps in the setup guide)
- Known quirks: the 9B model sometimes shows internal event numbers in replies; Google's handling of a separately
  moved occurrence when a whole series' time changes isn't asserted (Google decides).

## v2.0.0 — Telegram bot
- [x] Step 1: RBAC (Super User by Telegram id, read-only users, pending, blocked), categories, tables, 12 required tests
- [x] Step 2: Telegram long polling, approvals, owner commands and buttons, confirm cards, pause, rate limits
- [x] Step 3: Users & Permissions screen with conversations and access log
- [x] Groups: @mention / reply, answers by name, group-safe permissions, group approval
- [x] Step 4: group summaries (30-day retention, opt-out deletes, guests only for groups they post in)
- [x] Step 5: approved programs (Mac-app managed list, fixed args, confirm, owner only)
- [x] Step 6: docs, stable signing, packaged and acceptance-tested
- [ ] Live test of groups, summaries and programs with the real bot (needs you in Telegram)

## Future (architecture ready, not built)
- Desktop notifications (add a notification channel), voice input/output, Gmail,
  file/PDF upload and analysis, local semantic search over notes (embeddings via Ollama), Pomodoro,
  finance tracking, iOS app (reuse SwiftUI + backend API), Alembic migrations when the schema needs
  more than new nullable columns, a real Developer ID signature if the app is shared with others.
