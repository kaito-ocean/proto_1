# proto_1 — Architecture

## 1. The big picture (plain-language version)

proto_1 is three programs that cooperate, all on your Mac:

```
┌─────────────────────────────── proto_1.app ─────────────────────────────┐
│                                                                       │
│  SwiftUI app (all screens, Keychain, BackendManager)                  │
│     │  starts/stops + JSON over HTTP ▼                                 │
│  Python backend (FastAPI, bundled with PyInstaller)                   │
│     │  SQLite file in ~/Library/Application Support/sudoAI/           │
└─────┼─────────────────────────────────────────────────────────────────┘
      ├──HTTP (localhost:11434)──▶ Ollama  (separate app, runs the models)
      ├──HTTPS─────────────────▶ Notion API (only for sync, only if you configure it)
      ├──HTTPS─────────────────▶ Google Calendar API (only if you connect it)
      ├──HTTPS (long polling)──▶ Telegram Bot API (only if you add a bot token)
      └──HTTPS (GET only)──────▶ Canvas LMS API (only if you add a Canvas token)
```

- **SwiftUI app** – every screen (dashboard, chat, tasks, school, habits...), built
  natively. It launches the backend when you open the app and stops it when you quit.
- **Backend** – the brain and the record keeper. All data, all business rules, the
  AI loop, and all talking to Ollama/Notion live here. The Swift app never touches
  the database directly; it only calls the backend's JSON API.
- **Ollama** – runs the language model. Installed separately; we never bundle models.

### Decision: fully native SwiftUI UI (Next.js dropped)
Chosen on 2026-11-26. Consequences:
- No Node.js needed, ever. The stack is Swift + Python.
- Native look, feel and performance; built-in **Swift Charts** for habit/productivity
  charts; **SF Symbols** replace Lucide icons; light/dark mode comes from macOS.
- Rich Markdown (headings, lists, code blocks) isn't fully supported by SwiftUI's
  built-in `AttributedString(markdown:)` (inline only). We'll render block-level
  Markdown with a small custom renderer, or the `swift-markdown-ui` package if that
  proves too limited.
- A future mobile app (iOS) can share most SwiftUI code; Tauri is no longer relevant.

### Why keep a Python backend at all?
Keeping logic in the backend means the AI loop, Notion sync and data rules are
written once, are testable without the UI, and could later serve another client
(iOS app, CLI). The cost is managing a second process — which is exactly what
BackendManager does.

## 2. Project structure

```
proto_1/
├── backend/                  Python 3.13, managed with uv
│   ├── app/
│   │   ├── main.py           FastAPI app, startup/shutdown, /health
│   │   ├── config.py         settings from env (pydantic-settings)
│   │   ├── db/               models.py, session.py
│   │   ├── schemas/          Pydantic request/response models
│   │   ├── api/              one router per area: tasks, schedule, school, habits, chat, notion,
│   │   │                     google, calendar, users, telegram, programs, settings, notifications
│   │   ├── services/         business logic (no HTTP here): tasks, schedule, habits, scheduling
│   │   │                     engine, week planner, group messages, programs, llm/, notion/
│   │   ├── integrations/     google_calendar/ (OAuth, client, sync, events, availability),
│   │   │                     canvas/ (auth, read-only client, sync, syllabus parser, academic queries)
│   │   ├── security/         rbac.py: roles, permission categories, the authorization decision
│   │   ├── channels/         guest_chat.py, telegram/ (client, bot, HTML formatting)
│   │   └── ai/               tool registry (+ calendar/extra tools), routing, agent loop, prompts
│   ├── tests/
│   └── run_backend.py        entrypoint used by PyInstaller
├── macos/                    Swift Package (opens in Xcode); module PersonalAssistant → proto_1.app
│   └── PersonalAssistant/
│       ├── App/              app entry, BackendManager, KeychainStore
│       ├── API/              APIClient (async/await), Codable models, SSE stream reader
│       ├── Features/         Dashboard, Chat, Tasks, Schedule, School, Notes, Habits, Goals, Users,
│       │                     Settings (AI, Google, Scheduling, Notion, Telegram, Programs, Memory)
│       └── Shared/           design tokens, reusable views (cards, badges, Markdown)
├── scripts/                  build_backend.sh, build_app.sh, install_app.sh, make_dmg.sh,
│                             acceptance_test.sh, clean.sh, make_icon.swift
├── docs/                     this file; Notion, Google Calendar and Telegram setup guides
├── CHECKLIST.md
└── README.md
```

## 3. Database (SQLite → PostgreSQL-ready)

Defined in `backend/app/db/models.py` (tested in `backend/tests/test_models.py`).

| Area | Tables |
|---|---|
| Chat | `conversations`, `messages`, `pending_actions` (AI proposals awaiting your OK) |
| Memory | `memories` (explicitly saved facts; you can view/edit/delete) |
| School | `courses` (incl. weekly meeting times), `assignments` (incl. exams), `notes` (Markdown) |
| Planning | `tasks`, `events` |
| Habits | `habits`, `habit_logs` (one row per habit per day — enforced by the DB) |
| Goals | `goals` |
| System | `notifications`, `settings`, `notion_mappings`, `sync_records` |
| Google | `google_calendars`, `google_events` (local copy for offline use and fast free-time search) |
| People & access | `assistant_users`, `user_permissions`, `user_approval_requests`, `user_access_logs` |
| Telegram & programs | `telegram_group_messages` (30-day retention), `approved_programs` |
| Canvas (v2.1, local copy) | `canvas_courses`, `canvas_assignments`, `canvas_calendar_events`, `canvas_syllabuses`, `canvas_sync_history` |

Design choices worth knowing:
- **Class times aren't stored as events.** A course keeps its weekly pattern (e.g. Mon/Wed 09:00–10:15)
  and the schedule generates the meetings for whatever range you view, so changing a class time
  updates every week at once.
- **Habit streaks are computed, not stored**, from one log row per habit per day.
- **"Overdue" isn't stored.** It's computed (`due < now` and not completed), so it can never be stale.
- **All times stored in UTC**, converted to your time zone in the UI and when talking to the AI.
- **Enums stored as text**, no SQLite-specific types → switching to PostgreSQL is a connection-string change (plus Alembic migrations, which we add once the schema settles).
- **SQL injection** is prevented by using the ORM everywhere (parameterized queries); no hand-built SQL strings.

## 4. API (REST, all under `/api`)

| Resource | Endpoints |
|---|---|
| Health | `GET /health` (returns app id, version, instance id — used by BackendManager) |
| Tasks | `GET/POST /tasks`, `GET/PATCH/DELETE /tasks/{id}` — filters: `status, priority, q, due_before, sort` |
| Schedule | `GET /schedule?start&end` (events + class meetings, overlaps marked in `conflicts_with`), `GET/POST /events`, `GET/PATCH/DELETE /events/{id}` |
| School | `/courses`, `/courses/{id}`, `/assignments`, `/assignments/{id}` |
| Notes | `GET/POST /notes` (`course_id`, `q`), `GET/PATCH/DELETE /notes/{id}` |
| Habits | `/habits` (each with streak stats), `GET /habits/{id}/logs`, `PUT/DELETE /habits/{id}/logs/{day}` (one log per day), `GET /habits/completion?days` |
| Goals | `/goals` CRUD |
| Dashboard | `GET /dashboard/today` (schedule, free time, task counts, attention list, upcoming assignments, habits) |
| Chat | `GET/POST /conversations`, `PATCH/DELETE /conversations/{id}`, `POST /conversations/{id}/messages` (streams), `POST /actions/{id}/confirm`, `POST /actions/{id}/reject` |
| Memory | `/memories` CRUD |
| AI | `GET /ai/status`, `GET /ai/models` |
| Notion | `GET /notion/status`, `PUT/DELETE /notion/token`, `GET /notion/search?q&kind`, `GET /notion/pages/{id}`, `POST /notion/pages/{id}/import`, `GET /notion/fields`, `GET /notion/data_sources/{id}?entity`, `GET /notion/mappings`, `PUT/DELETE /notion/mappings/{entity}`, `POST /notion/sync[/{entity}]` |
| Settings | `GET /settings`, `PATCH /settings/ai`, `PATCH /settings/general` |
| Notifications | `GET /notifications`, `POST /notifications/{id}/read` |
| Google / Calendar | `/google/*` (client, connect, status, disconnect), `/calendar/*` (calendars, sync, events, availability, week-overview) |
| Users & access | `GET /users`, `POST /users/{id}/approve|reject|block|unblock|revoke`, `PUT /users/{id}/permissions`, `GET /users/{id}/conversation`, `GET /access-logs`, `GET/PUT /telegram/owner` |
| Telegram | `GET /telegram/status`, `PUT/DELETE /telegram/token`, `PUT /telegram/enabled`, `PUT /telegram/pause`, `GET/PUT /telegram/sharing`, `/telegram/groups` |
| Programs | `GET/POST /programs`, `DELETE /programs/{id}` |
| Canvas | `GET /canvas/status[?live]`, `PUT/DELETE /canvas/credentials`, `PUT /canvas/settings`, `POST /canvas/sync`, `POST /canvas/sync/syllabus`, `GET /canvas/sync/history`, `GET /canvas/courses[/{id}[/syllabus|/assignments[/{aid}]]]`, `GET /canvas/assignments?filter`, `GET /canvas/calendar`, `/canvas/exams`, `/canvas/schedule` |

Streaming chat uses **Server-Sent Events** (a standard way to push text chunks over one HTTP response).

## 5. AI architecture

### Model provider
`services/llm/` defines a small `LLMProvider` interface (`chat(messages, tools, stream)`,
`list_models()`, `health()`). `OllamaProvider` implements it. The model name, URL,
temperature and max tokens come from Settings, so switching models is a dropdown.

**Verified on your machine:** `qwen3.5:9b` returns native structured tool calls
through Ollama's `/api/chat` (`tools` parameter) at ~25 tokens/s.

### The agent loop (how a message is handled)
1. **Build context**: system prompt with today's date/time & time zone, your saved
   memories, and a compact snapshot (today's events, due-soon tasks/assignments,
   today's habit status). Bigger data (notes, full schedule) is fetched by tools on demand
   — this keeps the prompt small enough for a 9B model.
2. **Call the model** with only the tools the message is about (`ai/routing.py`): tool groups are
   picked from the message's words and the last two turns. Reading tool descriptions was most of the
   wait with a 9B model (5,800 tokens ≈ 9.5 s per round); this cut typical replies from 18–50 s to 5–16 s.
   A known tool the model calls anyway still runs (permission-checked like any other).
3. If the model calls tools:
   - **Read tools** (`get_tasks`, `get_schedule`, `search_notes`, `get_habit_progress`,
     `get_daily_summary`, `get_school_assignments`, `search_notion`) run immediately;
     results go back to the model; loop (max ~5 rounds).
   - **Write/destructive tools** (`create_task`, `update_task`, `delete_task`,
     `create_event`, `create_note`, `create_assignment`, `update_assignment`, `log_habit`,
     `create_notion_page`, `update_notion_page`) are **not executed**. The backend
     validates the arguments, stores a `PendingAction`, and the UI shows a confirm card
     ("Add *Finance study* tomorrow 10:00–11:00?").
4. You click **Confirm** → backend executes → the real result (or error) is saved
   in the conversation and shown. You click **Reject** → nothing happens.

This makes "the AI must not pretend to have done something" a property of the code,
not something we hope the model obeys: the model has no way to write data on its own.

### Guard rails (added after live testing with qwen3.5:9b)
- If the reply says it proposed/confirmed/added something but no tool was called in that turn, the app
  sends the model one automatic correction request (never saved as a user message).
- Identical proposals in one turn are merged; at most 6 model rounds per message.
- Search falls back to word matching ("emailing" finds "Email", "accounting notes" matches the course).
- Free time for today starts from the current time and every slot carries its length in minutes, so
  the model doesn't do time arithmetic.
- Confirm/cancel results are written into the conversation as tool messages, so the model knows what
  really happened on the next turn.

### Tool definitions
Each tool = Pydantic argument model + `kind` (read/write/destructive) + a function
calling the same service layer the REST API uses. The JSON schema sent to Ollama
is generated from the Pydantic model, so validation and docs never drift apart.

### Dates
Models output things like `"due_date": "tomorrow"` (seen in our smoke test). The
tool schema asks for ISO dates and the system prompt states the current date; the
backend also parses/validates, and the confirm card always shows the resolved date.

### Study features (summaries, flashcards, practice questions)
Implemented as prompts over notes fetched by `search_notes`. Output is split into
**"From your notes"** vs **"Additional explanation"** sections, and the prompt forbids
introducing facts into the first section that aren't in the source. Results can be
saved as a new note (via a confirmed `create_note`).

### Memory
- Conversation history (per conversation, trimmed to fit context).
- Structured app data (via tools).
- `memories` table: the AI may *propose* "Remember that you prefer studying mornings?"
  (a confirmed write action); Settings → Memory lets you edit/delete.
- Later phase: local embeddings via Ollama (`/api/embed`) + a local vector index for
  semantic note search. Nothing leaves your machine.

## 6. Notion integration

- **Auth**: an *internal integration token* (you create it at notion.so/my-integrations,
  then "share" specific pages/databases with it — Notion only lets it see what you share).
- **Storage**: the Swift app keeps the token in the macOS Keychain and hands it to the backend
  (`PUT /notion/token`) every time a backend becomes ready. The backend holds it **in memory only**.
  For backend-only development, `NOTION_TOKEN` in `backend/.env` also works. Responses only ever
  say configured/connected.
- **API version**: pinned to `2025-09-03`, where database tables are "data sources"; mappings store
  the data source id. Details and sync rules: [NOTION_SETUP.md](NOTION_SETUP.md).
- **Mapping**: Notion databases all have different columns. Settings → Notion lets you
  pick a database for each entity, then the backend fetches that database's schema and
  you map local fields (title, due date, status...) to its properties.
- **Sync** (one-way push: app → Notion, on demand): `sync_records` stores local id ↔ Notion page id,
  so re-syncing updates the existing page instead of creating a duplicate. A content hash skips
  unchanged rows. Never-synced rows first look for an unlinked page with the same title and link to
  it. Progress is committed row by row, so an interrupted sync never causes duplicates next time.
- **Errors/rate limits**: Notion allows ~3 requests/s; the client throttles, retries on
  429 using `Retry-After`, and surfaces readable errors. The app works fully offline;
  Notion failures never block local saves.
- **Limitations to know**: the API can't edit every block type, can't change a
  database's column types freely, and only sees shared pages.

## 6b. Google Calendar integration (v1.1)

```
backend/app/integrations/google_calendar/
  auth.py                 OAuth for installed apps: PKCE (S256) + state, loopback redirect to this backend
                          (http://localhost:<port>/), least-privilege scopes, refresh, invalid_grant → reconnect, revoke
  client.py               REST v3 via httpx: token header, 401 refresh-retry, backoff on 429/403-rate/5xx, paging
  sync_service.py         calendar list + per-calendar incremental sync (syncToken; 410 → full resync), local copy
  calendar_service.py     calendars (selection), event details (live refresh, recurrence text)
  event_service.py        create (client id → duplicate-safe), update (this|series), delete; series reloads
  availability_service.py freeBusy for selected calendars, offline fallback to the local copy
backend/app/services/scheduling_engine.py   busy = Google + local + classes + blocked; ranked slots; analysis
backend/app/services/week_planner.py        week load + tasks/deadlines/habits/goals + checked suggestions
backend/app/api/google.py, api/calendar.py  connection, sync, events, conflicts, availability, analysis
backend/app/ai/calendar_tools.py            8 assistant tools (shown when relevant)
```

- **Credentials:** client file and refresh token in the macOS Keychain (Swift), handed to the backend in memory
  at startup; the new refresh token is handed to the app once after sign-in. Never in SQLite, logs or prompts.
- **Source of truth:** Google. Tables `google_calendars` / `google_events` are a cache (one row per occurrence,
  like Google's singleEvents view), refreshed incrementally; cleared on disconnect.
- **Repeating events:** changes need scope `this` or `series`; without it the API answers 409 and the assistant
  tool refuses so the model asks. Series changes re-read the series (`events/{id}/instances`) because occurrence
  ids embed their start time.
- **Time zones:** times are sent with the user's IANA zone name so recurring events keep local time across DST;
  all arithmetic uses zoneinfo and compares elapsed time in UTC.
- **Assistant:** reading tools return short `event_ref`s and ready-to-quote `when` text (small models copy text
  more reliably than they convert dates); free time only ever comes from the engine. Live testing with
  qwen3.5:9b drove several rules: same-day moves use `new_time`, specific times are proposed directly,
  "N hours for X" uses `find_available_slots`.

## 6c. Telegram bot & access control (v2)

- **Transport**: long polling (`getUpdates`), so nothing on the internet connects to the Mac. The bot runs
  only while proto_1 is open; Disconnect stops it without touching the app's own assistant.
- **Identity**: the numeric Telegram user id only (verified by Telegram). Names and claims mean nothing.
  The owner id is set only from the Mac app.
- **Roles** (`security/rbac.py`): SUPER_USER (owner), READ_ONLY (approved, deny-by-default categories),
  PENDING, BLOCKED. `check_permission` runs inside `tools.execute()` before every tool call and re-reads
  the user from the database, so revocations apply mid-conversation. The model is never the authority.
- **Groups**: answers only when @mentioned or replied to; replies by name. In groups everyone (owner
  included) gets only group-safe categories (general AI, free/busy, plus calendar details if the owner
  allows it); separate history per group; groups need approval unless the owner added the bot.
- **Owner switches**: pause, schedule sharing (approved / groups / everyone), one question per 30 s for
  everyone except the owner, group summaries (30-day retention), approved programs (fixed path and
  arguments, no shell, always confirmed, owner only).

## 6d. Canvas LMS integration (v2.1, read-only)

```
backend/app/integrations/canvas/
  auth.py          address check (HTTPS only, no local/private hosts, no paths), token cleanup, Auth/TokenAuth
                   (an OAuth2 class can be added later: the client only calls auth.headers() / auth.refresh())
  client.py        GET-only client: Link-header pagination (same host only, refuses truncated lists), retries on
                   403 "Rate Limit Exceeded"/429/5xx/network, readable CanvasError(kind)
  html_text.py     Canvas HTML → text (headings, lists, table rows) + links
  syllabus.py      sections + per-topic verbatim excerpts, grading distribution, dated exam mentions, emails
  sync_service.py  upsert by Canvas id, deadline change tracking, archival (active=False / removed=True), history
  school_mirror.py copies Canvas → `courses`/`assignments` (link by name, per-field `canvas_snapshot`)
  academic.py      the read functions (get_all_courses, get_upcoming_assignments, get_exam_schedule, …)
  state.py         in-memory credentials, client, sync; non-secret settings row `canvas`
backend/app/api/canvas.py                 Mac app endpoints
backend/app/ai/crud_tools.py              create/update/delete for habits, goals, courses, assignments, notes, events
backend/app/integrations/canvas/documents.py   PDF (pypdf) / .docx / HTML / text → syllabus text
backend/app/ai/canvas_tools.py            canvas_courses, canvas_assignments, canvas_calendar, canvas_syllabus, academic_workload
backend/app/channels/telegram/canvas_commands.py   /courses … /canvas_status
```

- **Credentials:** Keychain item `canvas-credentials` (address + token), handed over after each backend start, kept
  in memory only; `CANVAS_BASE_URL`/`CANVAS_API_TOKEN` env vars for backend-only runs. Switching to another Canvas
  site clears the local copy.
- **Sync:** an in-process loop like the Google one checks every minute and syncs when the last good sync is older
  than the interval (default 30 min; after an auth error it waits a full interval). Syllabuses: weekly or on demand.
  One course failing → `partial`; auth/network failure → `error`, existing data kept.
- **Assistant:** tools are offered only once Canvas data exists and the message is about school; results are
  structured and kept under the 6,000-character tool-result limit (long lists are shortened and the omission is
  reported). Grades are included only for the owner in a private context.
- **Permissions:** Canvas read tools and commands = `AUTHORIZED_READ` + `Category.ACADEMICS`; academic workload
  (mixes the owner's calendar) = `OWNER_READ`; sync/status commands = `OWNER_ADMIN`.

## 6e. Daily Assistant (v2.2)

- `services/assistant.py`: settings (`assistant` row), state (`assistant_state`: what was sent, pauses, last
  check-in, Canvas run seen), `tick()` every minute from `_assistant_loop` in main.py. Plain rules decide when;
  the model only writes briefings and check-ins (plain-text fallback). Dedupe through `notifications.dedupe_key`.
- Delivery: Notification row (bell, link → AI Assistant) + a message in the "Daily assistant" conversation (channel
  `assistant`; suggestions are PendingActions attached to that message) + Telegram via an outbox drained by the
  loop (`TelegramBot.send_owner`; `act:` buttons reuse confirm/cancel) + `GET /assistant/desktop_feed` polled by
  the Mac app's `DesktopNotifier` (UserNotifications). `TelegramForward` forwards regular reminders.
- Mac app: `MenuBarExtra`, `applicationShouldTerminateAfterLastWindowClosed` follows "keep running",
  `SMAppService.mainApp` for open at login.

## 6f. Academic Intelligence System (v3.0)

See [ACADEMIC_SYSTEM.md](ACADEMIC_SYSTEM.md). `backend/app/academic/` (manager, context, priority, planner, breakdown,
syllabus_facts, documents, retrieval, study, grades, lectures, analytics, jobs, llm, settings), tools in
`ai/academic_tools.py` (registered by topic group), Telegram commands in `channels/telegram/academic_commands.py`,
API in `api/academic.py`, Mac screen `Features/Academics/`. Long work runs in `_academic_jobs_loop`. The
`proto_1-helper` (Swift, Vision OCR) ships in the app's Resources. The backend bundle includes faster-whisper.

## 7. Native shell & packaging

- **Schema changes**: until Alembic is introduced, startup runs a small forward-only step that adds
  new nullable columns to existing tables (never drops or rewrites data).
- **Why a Swift Package instead of an `.xcodeproj`?** Xcode opens `Package.swift`
  directly and runs it with ⌘R, the files are plain text (easy to review in git), and
  `scripts/build_app.sh` assembles the `.app` bundle (Info.plist, bundled backend, signing).
- **BackendManager (Swift, `@MainActor @Observable` class)**:
  1. Read `backend.lock.json` (owner-only permissions) in the data folder. If another app
     instance owns a healthy backend that accepts its token, *use it but don't own it* —
     never stop it. Stale locks from crashes are removed.
  2. Otherwise spawn the backend (`Process`) on a free port with a random per-launch
     **auth token**, passing data directory, port, token and the app's PID via environment variables.
  3. Poll `/health` until ready (timeout → readable error screen with log location).
  4. Watch for unexpected exit → restart with backoff (max 3 tries), then show error.
  5. On quit: send SIGTERM, wait up to ~5 s for uvicorn's graceful shutdown (DB sessions
     closed), then SIGKILL only if needed. The backend also exits on its own if its parent
     process disappears (guards against orphans if the app crashes).
- **Reminders**: a background task in the backend scans every minute and inserts `notifications`
  rows with a unique `dedupe_key`, so a reminder is never created twice (also across restarts).
  Delivery goes through a `Channel` list (only in-app today), so desktop notifications can be added
  without touching the scanner.
- **Packaging the backend: PyInstaller (`--onedir`)**. Chosen over Nuitka because it is
  the most widely used and predictable on Apple Silicon, builds in seconds rather than
  minutes, and FastAPI/uvicorn/SQLAlchemy are well supported. `--onedir` (not `--onefile`)
  avoids unpacking to a temp folder on every launch → faster start, fewer Gatekeeper issues.
  The folder goes in `proto_1.app/Contents/Resources/backend/`. `scripts/build_backend.sh`
  runs the tests, packages, then starts the result once as a smoke test. Verified: it links only macOS
  system libraries and runs with an empty environment.
- **Data location**: production → `~/Library/Application Support/sudoAI/` (DB, logs);
  survives updates/reinstalls. Development → `backend/data/` (created on first dev run).
- **Dev vs prod**: In Debug builds, BackendManager runs `backend/.venv/bin/python run_backend.py`
  with `PROTO_1_RELOAD=1` (hot reload, verbose logs, data in `backend/data/`). It runs the venv
  Python directly rather than `uv run` so no in-between process can be orphaned.
  Set `PROTO_1_USE_BUNDLED=1` to test the packaged backend from a Debug build. Release builds
  run the bundled PyInstaller backend with data in Application Support.
- **Distribution**: `scripts/build_app.sh` → `.app`; `scripts/make_dmg.sh` → DMG via
  `hdiutil` (built into macOS); `scripts/install_app.sh` copies into /Applications. Signing: an Apple
  Development certificate when present (its Team ID lets Keychain "Always Allow" survive updates), else a
  self-signed "proto_1 Local Signing" certificate, else ad-hoc. A downloaded copy would need
  right-click → Open once.
- **Acceptance tests**: `scripts/acceptance_test.sh` launches the installed app and checks startup,
  chat (incl. a tool call), persistence across restarts, Ollama-failure handling, graceful shutdown,
  and that a force-killed app doesn't leave its backend running.

## 8. Security & privacy

- Backend listens on **127.0.0.1 only**.
- Every API request must carry the per-launch auth token (`Authorization: Bearer`), and
  the backend rejects unexpected `Host` headers. Without this, any website open in your
  browser could try to call `localhost` APIs (DNS-rebinding / CSRF); with it, only our app can.
- Secrets: Keychain/env only, never in the DB, never returned to the frontend, never logged.
- Logs record request paths/status/timings, never message content, note text, or tokens.
- All inputs validated by Pydantic; ORM-only DB access.
- AI runs locally in Ollama; no external AI service is called. Notion receives only
  the data you explicitly sync.
- Telegram messages pass through Telegram's servers (bot chats aren't end-to-end encrypted). Access
  decisions are logged without message content.

## 9. Known risks / technical problems to plan for

| Risk | Mitigation |
|---|---|
| 16 GB RAM: the 9B model uses ~7.7 GB | Cap context at 8–16k tokens; offer `qwen3.5:4b`-class fallback in settings; keep prompts compact |
| Small models make tool-call mistakes (wrong args, invented dates) | Pydantic validation, confirm cards showing resolved values, max tool rounds, clear error messages back to the model |
| qwen3.5 "thinking" mode is slow | Disable thinking for normal chat (`think: false`); allow it for study/planning tasks |
| Port already in use by something else | Health check verifies the app id; fall back to another free port |
| Time zones / "tomorrow" ambiguity | Store UTC, inject local date/zone into prompts, show resolved times before saving |
| PyInstaller hidden imports (uvicorn workers etc.) | Explicit `--hidden-import`/`--collect-submodules`; packaged-app smoke test in CI script |
| Gatekeeper blocking an unsigned app | Local signing + documented first-launch step |
| Someone in a Telegram chat tries to talk the model into more access | Permissions decided in code before every tool call; prompts warn about injected instructions |
| Notion schema drift (you rename a column) | Validate mapping before each sync; report which property is missing |
