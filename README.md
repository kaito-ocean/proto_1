# sudoAI — Personal AI Productivity Assistant

A local-first Mac app: an AI assistant (running on your Mac through Ollama) plus a dashboard, tasks,
schedule, school (courses, assignments, exams), notes, habits, goals, reminders, and optional Notion sync.
Your data stays in a local SQLite database; nothing is sent to an AI service on the internet.

**Version 1.1.0** (Google Calendar) — see [CHANGELOG.md](CHANGELOG.md). Packaged app tested from /Applications (23/23 acceptance checks).
See [CHECKLIST.md](CHECKLIST.md) for details and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it works.

## Install (everyday use)
Requirements: a Mac with Apple Silicon and [Ollama](https://ollama.com/download) with a model that
supports tools (tested: `qwen3.5:9b`). The app never downloads models by itself.

1. Open `dist/sudoAI.dmg` and drag **sudoAI** into **Applications**
   (or run `scripts/install_app.sh`).
2. Open **sudoAI** from Applications or Launchpad. A copy built on this Mac opens normally;
   a copy downloaded from elsewhere needs right-click → **Open** → **Open** once (it's signed for personal use).
3. The app starts its own backend, checks Ollama, and opens the dashboard. Quitting the app stops everything.

Your data is in `~/Library/Application Support/sudoAI/` (database and logs). Installing a new version or
reinstalling keeps it. Your Notion token (if any) is in the macOS Keychain.

## Using it
- **Calendar:** Day / Week / Month views of your Google Calendar, local events and class times; **Find time**
  (ranked free slots) and **Week overview** (load, deadlines, suggestions). Connect Google in
  **Settings → Google Calendar** — see [docs/GOOGLE_CALENDAR_SETUP.md](docs/GOOGLE_CALENDAR_SETUP.md).
- **⌘N** adds a task, event, note or habit from anywhere. The **bell** shows reminders.
- **AI Assistant:** ask in plain language — "What's due this week?", "Plan my day",
  "I went to the gym and studied two hours", "Summarize my accounting notes and make 10 flashcards",
  "Give me my weekly report". The assistant looks things up itself; anything that would change your data
  appears as a card with **Confirm / Cancel**, and nothing changes until you confirm.
- **Canvas LMS (read-only):** courses, assignments, deadlines, exams and syllabuses from your university's
  Canvas, for questions like "What's due this week?" or "What's the late policy in accounting?", plus
  Telegram commands (/courses, /deadlines, /exams…). Connect in **Settings → Canvas LMS** — see
  [docs/CANVAS_SETUP.md](docs/CANVAS_SETUP.md).
- **Academics (v3):** study plans in your free time, assignment breakdowns, questions answered from your own
  slides/notes/lectures with citations, flashcards and quizzes, grade and GPA calculations, syllabus facts, lecture
  transcription — in the **Academics** screen, the chat and Telegram. See [docs/ACADEMIC_SYSTEM.md](docs/ACADEMIC_SYSTEM.md).
- **Daily Assistant:** a morning briefing, an evening review, check-ins every few hours and suggestions (study
  time for close deadlines, Canvas updates, clashes), in the app, Telegram and Mac notifications; times and
  frequency in **Settings → Daily Assistant**. Keeps working from the menu bar — see
  [docs/DAILY_ASSISTANT.md](docs/DAILY_ASSISTANT.md).
- **Telegram:** talk to your assistant from your phone, approve other people with read-only access you choose,
  use it in groups by @mentioning it, get group summaries, and start approved programs (always confirmed).
  See [docs/TELEGRAM_SETUP.md](docs/TELEGRAM_SETUP.md). **Users** in the sidebar shows everyone, their access,
  conversations and an access log.
- **Settings:** AI model and connection test, time zone, theme, Google Calendar, scheduling preferences,
  reminders, saved memories, Notion
  ([setup guide](docs/NOTION_SETUP.md)).

## Development
One-time setup:
```bash
cd ~/Desktop/sudoAI/backend && uv sync
```
Run the app in development mode (backend from source with hot reload, data in `backend/data/`):
- **Xcode:** File → Open → `macos/Package.swift`, scheme *PersonalAssistant*, ⌘R; or
- `scripts/build_app.sh --dev`, then open `dist/app.noindex/sudoAI.app`.

> **macOS Desktop permission (development builds only):** because the project is in `~/Desktop`, macOS asks
> whether *sudoAI* may access the Desktop folder the first time each new development build starts
> its backend. Click **Allow** (if startup seems stuck, look for that dialog). The installed app doesn't need it.

Backend only: `SUDOAI_DEV=1 uv run uvicorn --factory app.main:create_app --port 8765 --reload`
(API docs at http://127.0.0.1:8765/docs; auth is off when `SUDOAI_AUTH_TOKEN` isn't set).

## Stop Keychain prompts after updates (one-time, optional)
macOS asks before sudoAI may read its saved keys (Google, Notion, Telegram, Canvas). It remembers **Always Allow** across
updates only when the app is signed with an Apple-issued certificate (one with a Team ID).
- **Best:** an Apple Development certificate. In Xcode → Settings → Accounts, add your Apple ID and click
  *Manage Certificates → + → Apple Development* (free). `scripts/build_app.sh` uses it automatically.
  After the first launch with it, choose **Always Allow** once.
- **Fallback:** a self-signed certificate named `sudoAI Local Signing` (Keychain Access → Certificate Assistant →
  Create a Certificate…, type *Code Signing*). Its identity is stable, but macOS may still ask after updates.
- Without either, builds are signed ad-hoc and every update asks again.
- To force a specific certificate: `SUDOAI_SIGN_IDENTITY=<SHA-1> scripts/build_app.sh`.

## Building the release
```bash
scripts/build_backend.sh
```
Runs the tests, packages the backend with PyInstaller, and smoke-tests the result.
```bash
scripts/build_app.sh
```
Release Swift build + bundled backend + icon + ad-hoc signature → `dist/app.noindex/sudoAI.app` (a folder Spotlight ignores, so only the installed app appears in search).
```bash
scripts/install_app.sh
```
Copies the app into /Applications (your data is untouched).
```bash
scripts/make_dmg.sh
```
Creates `dist/sudoAI.dmg`.
```bash
scripts/acceptance_test.sh
```
Drives the installed app: startup, chat, persistence, Ollama failure, no leftover processes.

## Cleaning up
`scripts/clean.sh` deletes build output and caches (about 500 MB); the build scripts recreate them.

## Tests
```bash
cd backend && uv run pytest
```
300 tests; the AI model, Notion, Google, Telegram and Canvas are faked, so no accounts are needed.
```bash
cd macos && swift test
```
41 tests, including decoding real backend responses.

## Privacy
- The backend listens on 127.0.0.1 only and requires a per-launch secret that only the app knows.
- AI runs in Ollama on this Mac. Notion receives only what you sync or ask the assistant to create.
- Logs contain request paths and timings, never message text, note content, search terms or tokens.
- Telegram: messages to the bot travel through Telegram's servers (bot chats aren't end-to-end encrypted).
  Who may see what is decided by the backend, never by the AI. Group messages are kept only for allowed groups
  with Summaries on, for 30 days. Access decisions are logged without message content.
- Canvas: read-only. The token stays in the Keychain; a local copy of your course data is kept in the database
  so answers are fast and work offline. Grades are shown only to you.
- Don't store other people's confidential information (e.g. student records) in this personal app.
