# sudoAI — Architecture

## 1. The big picture (plain-language version)

sudoAI is three programs that cooperate, all on your Mac:

```
┌──────────────────────── PersonalAssistant.app ────────────────────────┐
│                                                                       │
│  SwiftUI shell (native window, menu bar, Keychain, BackendManager)    │
│     │  starts/stops ▼                    shows ▼                       │
│  Python backend (FastAPI)  ◀──HTTP──  Web UI (Next.js, in a WKWebView) │
│     │  SQLite file in ~/Library/Application Support/sudoAI/           │
└─────┼─────────────────────────────────────────────────────────────────┘
      ├──HTTP (localhost:11434)──▶ Ollama  (separate app, runs the models)
      └──HTTPS─────────────────▶ Notion API (only for sync, only if you configure it)
```

- **Swift shell** – the "real" Mac app. It owns the window, launches the backend
  when you open the app, and shuts it down when you quit.
- **Backend** – the brain and the record keeper. All data, all business rules, the
  AI loop, and all talking to Ollama/Notion live here. Nothing else touches the DB.
- **Web UI** – the screens (dashboard, chat, tasks...). Built with Next.js and
  exported as plain static files that the backend serves; the Swift shell displays
  them in a built-in browser view (WKWebView).
- **Ollama** – runs the language model. Installed separately; we never bundle models.

### Why a web UI inside a native app?
You asked for both Next.js/shadcn **and** a native SwiftUI app. Building the UI
twice would double the work. Instead SwiftUI gives us the native parts (launching,
process management, Keychain, Dock icon, notifications later) and the UI is written
once in React. This is the same approach Tauri uses, so a later Tauri or mobile
version can reuse the web UI unchanged.

### Why static export instead of a Next.js server?
A Next.js server would be a *second* background process needing Node.js at runtime.
Static export means the packaged app needs no Node at all — the Python backend
serves the HTML/JS files. Node is only needed on your machine while developing.

## 2. Project structure

```
sudoAI/
├── backend/                  Python 3.13, managed with uv
│   ├── app/
│   │   ├── main.py           FastAPI app, startup/shutdown, /health
│   │   ├── config.py         settings from env (pydantic-settings)
│   │   ├── db/               models.py, session.py
│   │   ├── schemas/          Pydantic request/response models
│   │   ├── api/              one router per area: tasks, events, school, notes,
│   │   │                     habits, goals, chat, memories, notion, settings, notifications
│   │   ├── services/         business logic (no HTTP here): tasks, schedule, habits,
│   │   │                     llm/ (provider interface + ollama), notion/, reminders
│   │   └── ai/               tool registry, agent loop, context builder, prompts
│   ├── tests/
│   └── run_backend.py        entrypoint used by PyInstaller
├── web/                      Next.js + TypeScript + Tailwind + shadcn/ui (static export)
├── macos/                    Xcode project: PersonalAssistant (SwiftUI)
│   └── PersonalAssistant/    App, BackendManager, WebView, KeychainStore
├── scripts/                  build_backend.sh, build_app.sh, make_dmg.sh, dev.sh
├── docs/                     this file, Notion setup guide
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

Design choices worth knowing:
- **"Overdue" isn't stored.** It's computed (`due < now` and not completed), so it can never be stale.
- **All times stored in UTC**, converted to your time zone in the UI and when talking to the AI.
- **Enums stored as text**, no SQLite-specific types → switching to PostgreSQL is a connection-string change (plus Alembic migrations, which we add once the schema settles).
- **SQL injection** is prevented by using the ORM everywhere (parameterized queries); no hand-built SQL strings.

## 4. API (REST, all under `/api`)

| Resource | Endpoints |
|---|---|
| Health | `GET /health` (returns app id, version, instance id — used by BackendManager) |
| Tasks | `GET/POST /tasks`, `GET/PATCH/DELETE /tasks/{id}` — filters: `status, priority, q, due_before, sort` |
| Events | `GET/POST /events` (`from`,`to` range), `PATCH/DELETE /events/{id}`, `GET /events/conflicts` |
| School | `/courses`, `/courses/{id}`, `/assignments`, `/assignments/{id}` |
| Notes | `GET/POST /notes` (`course_id`, `q`), `GET/PATCH/DELETE /notes/{id}` |
| Habits | `/habits`, `POST /habits/{id}/log`, `DELETE /habits/{id}/log/{day}`, `GET /habits/{id}/stats` (streaks, %) |
| Goals | `/goals` CRUD |
| Dashboard | `GET /dashboard/today`, `GET /dashboard/week` |
| Chat | `GET/POST /conversations`, `PATCH/DELETE /conversations/{id}`, `POST /conversations/{id}/messages` (streams), `POST /actions/{id}/confirm`, `POST /actions/{id}/reject` |
| Memory | `/memories` CRUD |
| AI | `GET /ai/status`, `GET /ai/models` |
| Notion | `GET /notion/status`, `GET /notion/search`, `GET /notion/pages/{id}`, `GET /notion/databases/{id}/schema`, `/notion/mappings` CRUD, `POST /notion/sync/{entity}` |
| Settings | `GET/PATCH /settings`, `PUT /settings/secrets/notion` (write-only; never returned) |
| Notifications | `GET /notifications`, `POST /notifications/{id}/read` |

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
2. **Call the model** with the tool list.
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
- **Storage**: production → macOS Keychain; development → `backend/.env` (git-ignored).
  The token is write-only through the API; responses only ever say "configured: yes/no".
- **Mapping**: Notion databases all have different columns. Settings → Notion lets you
  pick a database for each entity, then the backend fetches that database's schema and
  you map local fields (title, due date, status...) to its properties.
- **Sync** (one-way push first: app → Notion, on demand): `sync_records` stores
  local id ↔ Notion page id, so re-syncing updates the existing page instead of creating
  a duplicate. A content hash detects whether anything changed.
- **Errors/rate limits**: Notion allows ~3 requests/s; the client throttles, retries on
  429 using `Retry-After`, and surfaces readable errors. The app works fully offline;
  Notion failures never block local saves.
- **Limitations to know**: the API can't edit every block type, can't change a
  database's column types freely, and only sees shared pages.

## 7. Native shell & packaging

- **BackendManager (Swift, `actor`)**:
  1. Check `GET http://127.0.0.1:<port>/health`. If a healthy sudoAI backend answers
     (another instance), *use it but don't own it* — never kill it.
  2. Otherwise spawn the bundled backend (`Process`), passing a data directory,
     port, and a random per-launch **auth token** via environment variables.
  3. Poll `/health` until ready (timeout → readable error screen with log location).
  4. Watch for unexpected exit → restart with backoff (max 3 tries), then show error.
  5. On quit: send SIGTERM, wait up to ~5 s for uvicorn's graceful shutdown (DB sessions
     closed), then SIGKILL only if needed. The backend also exits on its own if its parent
     process disappears (guards against orphans if the app crashes).
- **Packaging the backend: PyInstaller (`--onedir`)**. Chosen over Nuitka because it is
  the most widely used and predictable on Apple Silicon, builds in seconds rather than
  minutes, and FastAPI/uvicorn/SQLAlchemy are well supported. `--onedir` (not `--onefile`)
  avoids unpacking to a temp folder on every launch → faster start, fewer Gatekeeper issues.
  The folder goes in `PersonalAssistant.app/Contents/Resources/backend/`.
- **Data location**: production → `~/Library/Application Support/sudoAI/` (DB, logs);
  survives updates/reinstalls. Development → `backend/data/`.
- **Dev vs prod**: In Xcode Debug builds, BackendManager runs `uv run uvicorn --reload`
  from the repo and the WebView points at the Next.js dev server (hot reload). Release builds
  use the bundled backend + static UI.
- **Distribution**: `scripts/build_app.sh` → `.app`; `scripts/make_dmg.sh` → DMG via
  `hdiutil` (built into macOS). The app is signed ad-hoc for personal use (no paid Apple
  developer account needed); first launch needs right-click → Open.

## 8. Security & privacy

- Backend listens on **127.0.0.1 only**.
- Every API request must carry the per-launch auth token (header), and the backend
  checks the `Host` header. Without this, any website open in your browser could
  try to call `localhost` APIs (DNS-rebinding / CSRF); with it, only our app can.
- Secrets: Keychain/env only, never in the DB, never returned to the frontend, never logged.
- Logs record request paths/status/timings, never message content, note text, or tokens.
- All inputs validated by Pydantic; ORM-only DB access.
- AI runs locally in Ollama; no external AI service is called. Notion receives only
  the data you explicitly sync.

## 9. Known risks / technical problems to plan for

| Risk | Mitigation |
|---|---|
| 16 GB RAM: the 9B model uses ~7.7 GB | Cap context at 8–16k tokens; offer `qwen3.5:4b`-class fallback in settings; keep prompts compact |
| Small models make tool-call mistakes (wrong args, invented dates) | Pydantic validation, confirm cards showing resolved values, max tool rounds, clear error messages back to the model |
| qwen3.5 "thinking" mode is slow | Disable thinking for normal chat (`think: false`); allow it for study/planning tasks |
| Port already in use by something else | Health check verifies the app id; fall back to another free port |
| Time zones / "tomorrow" ambiguity | Store UTC, inject local date/zone into prompts, show resolved times before saving |
| PyInstaller hidden imports (uvicorn workers etc.) | Explicit `--hidden-import`/`--collect-submodules`; packaged-app smoke test in CI script |
| Gatekeeper blocking an unsigned app | Ad-hoc signing + documented first-launch step |
| Notion schema drift (you rename a column) | Validate mapping before each sync; report which property is missing |
