# Development checklist

Legend: [x] done & tested · [ ] not started · [~] in progress

## v1.0.0 (2026-11-26)
- [x] Phases 1–7: environment, architecture, MVP, productivity, Notion, AI, polish & packaging (details in CHANGELOG.md)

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

## v2.1.0 — Canvas LMS (read-only)
- [x] Phase 1: inspection (SQLite, Keychain hand-off, in-process loops, RBAC, tool routing)
- [x] Phase 2: auth (HTTPS-only address check, Bearer token, pluggable for OAuth2, readable auth errors)
- [x] Phase 3: courses, assignments + submission status, syllabus (body, linked/named files), calendar events
- [x] Phase 4: canvas_courses / canvas_assignments / canvas_calendar_events / canvas_syllabuses / canvas_sync_history
- [x] Phase 5: full + incremental sync, deadline changes, archival, partial failures, background loop, intervals
- [x] Phase 6: 5 read-only assistant tools, routing, prompt rules, result-size budget; live-tested with qwen3.5:9b
- [x] Phase 7: 9 Telegram commands with category-based access
- [x] Phase 8: academic workload next to Google Calendar / local schedule (conflicts, heavy days, free hours)
- [x] Phase 9: Settings → Canvas LMS, 42 backend + 3 Swift tests, docs, packaged and acceptance-tested
- [x] Polish: estimates, de-duplicated answers, exams vs quizzes, PDF/Word syllabuses, busy time, School copy rules
- [x] Assistant create/edit/delete for habits, goals, courses, assignments, notes, events (live-tested)
- [ ] Connect your real Canvas account and try it (needs your token: docs/CANVAS_SETUP.md)

## v2.2.0 — Daily Assistant
- [x] Settings (briefing times, check-in frequency and window, quiet hours, limits, suggestion types, delivery)
- [x] Briefings, check-ins, study/Canvas/clash suggestions, learning from skips; live-tested with qwen3.5:9b
- [x] Telegram + Mac notifications, Daily assistant chat with confirm cards, menu bar, open at login
- [x] 16 backend + 3 Swift tests; packaged and acceptance-tested
- [ ] Try a full day with it running (needs you)

## v3.0.0 — Academic Intelligence System
- [x] Phase 0: audit, plan, git checkpoint (tag v2.2.0, branch academic-intelligence); models installed
- [x] Phases 1–8: foundation, syllabus, assignments, planner, study assistant, grades, lectures, analytics
- [x] Phase 9: Mac app screen + API, integration tests, live tests with qwen3.5:9b, packaged app verified
- [ ] Use it for a real week with your Canvas data and send me what to adjust

## Future (architecture ready, not built)
- Desktop notifications (add a notification channel), voice input/output, Gmail,
  file/PDF upload and analysis, local semantic search over notes (embeddings via Ollama), Pomodoro,
  finance tracking, iOS app (reuse SwiftUI + backend API), Alembic migrations when the schema needs
  more than new nullable columns, a real Developer ID signature if the app is shared with others.
