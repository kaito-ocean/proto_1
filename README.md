# Personal AI Productivity Assistant

A local-first Mac app: an AI assistant (running on your Mac through Ollama) plus an autonomous **agent** that
researches, organizes and works in the background under your rules, a dashboard, a to-do list, calendar, academics
(classes, assignments, exams, grades), notes, habits, goals, a video watch-later library, weather, reminders, four
themes, and optional Google Calendar, Canvas, Notion and Telegram connections.
Your data stays in a local SQLite database; nothing is sent to an AI service on the internet.

**Version 3.6.0** (To-Do List) — see [CHANGELOG.md](CHANGELOG.md) and [docs/AGENT.md](docs/AGENT.md).
See [CHECKLIST.md](CHECKLIST.md) for details, [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it works and
[docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md) for the UI design system.

## Install (everyday use)
Requirements: a Mac with Apple Silicon and [Ollama](https://ollama.com/download) with a model that
supports tools. Tested with two, and you can switch between them at any time:

| Model | Download | Best for |
|---|---|---|
| `qwen3.5:4b` (**Light**) | ~4 GB | everyday chat, briefings and check-ins; faster, keeps the Mac cooler |
| `qwen3.5:9b` (**Full**) | ~7.6 GB | long or tricky questions; slower, uses more memory |

```bash
ollama pull qwen3.5:4b
```
```bash
ollama pull qwen3.5:9b
```
`nomic-embed-text` is used for searching your notes and class materials. The app never downloads models by itself.

1. Open `dist/proto_1.dmg` and drag **proto_1** into **Applications**
   (or run `scripts/install_app.sh`).
2. Open **proto_1** from Applications or Launchpad. A copy built on this Mac opens normally;
   a copy downloaded from elsewhere needs right-click → **Open** → **Open** once (it's signed for personal use).
3. The app starts its own backend, checks Ollama, and opens the dashboard. Quitting the app stops everything.

Your data is in `~/Library/Application Support/sudoAI/` (database and logs). Installing a new version or
reinstalling keeps it. Your Notion token (if any) is in the macOS Keychain.

## Using it
- **Dashboard:** today's numbers, weather, your day on a timeline, what needs attention, where your time goes
  (sleep, getting ready for bed, other events, free time — today or this week), habits by week, charts, and
  boxes for the AI and the Telegram bot.
- **AI model:** pick **Light · 4B** or **Full · 9B** on the dashboard's **AI assistant** box (also at the top
  of the chat and in **Settings → AI**). The box works while the AI is off: choose a model, then **Start** opens
  Ollama in the background and loads it; **Stop AI** quits Ollama and frees the memory. Switching models frees the
  old one first, so both are never loaded together. The AI never starts by itself.
- **Weather:** current conditions, the next 24 hours, 3 days, and severe-weather alerts (US) on the dashboard,
  with what to wear, what to bring, changes to prepare for, and warnings for outdoor plans and trips in your
  calendar — for today or tomorrow. The morning briefing gets a **Weather Today** section and the evening review
  **Tomorrow's Weather**. Location comes from your Mac (rounded to about 1 km) or a city you choose; units and
  where weather appears are in **Settings → Weather**. The advice is worked out from the forecast by fixed rules;
  the AI only rewords one sentence, and if the forecast can't be reached nothing is guessed.
- **Calendar:** Day / Week / Month views of your Google Calendar, local events and class times, one colour per
  activity; **New Event** with a duration picker; **Find time**
  (ranked free slots) and **Week overview** (load, deadlines, suggestions). Connect Google in
  **Settings → Google Calendar** — see [docs/GOOGLE_CALENDAR_SETUP.md](docs/GOOGLE_CALENDAR_SETUP.md).
- **To-Do List** (Planning): three parts — navigation (Inbox, Today, Upcoming, All Tasks, Completed, and your
  Projects with icon, colour and counts), the list, and a details panel.
  - **Today** opens with a short overview (tasks left, high priority, overdue, next deadline, done today, this
    week's progress, time tracked) and sections Overdue · Priorities · Scheduled Today · Anytime Today.
    **Upcoming** is an agenda grouped by day; **Completed** is grouped by the day you finished.
  - **Quick add (⇧⌘N):** type naturally — “Finance homework tomorrow 5pm !high #university every week” — and see
    what was understood before adding. Enter adds, Esc cancels, Tab moves between fields.
  - **Details panel:** notes, due date (with or without a time), priority (Low / Normal / High / Urgent), project,
    repeat, reminder, tags, subtasks with “3 of 5” progress (finishing the last one completes the task), and the
    timer with estimated vs actual time.
  - Right-click a task to change priority, due date or project, duplicate, complete or delete it. Completing,
    deleting and moving show **Undo**. Drag to reorder in Inbox, All Tasks and projects. Search covers titles,
    notes, projects and tags; filter by priority, due date or status; sort by Smart, Manual, Due, Priority,
    Newest or Alphabetical.
  - **Repeating tasks** add the next one when completed; **reminders** arrive as Mac notifications and on Telegram.
  - **AI helpers** (local, suggestions only): Suggest Steps, Suggest Priority, What Next?, and Plan My Day, which
    fits today's tasks into your free time and can add them to the calendar.
  - The AI chat and Telegram use the same tasks: “add buy milk to my Home project”, “break my essay into steps”.
- **⌘N** adds a task, event, note or habit from anywhere (in the To-Do List, **⇧⌘N** opens quick add). The
  **bell** shows reminders.
- **Sidebar:** Today (Dashboard, AI Assistant, Agent) · Planning (Calendar, To-Do List, Habits, Goals) · Knowledge
  (Academics, Notes) · Entertainment (Video) · People (Users), with Settings at the bottom.
- **AI Assistant:** every message and check-in shows its time. Ask in plain language — "What's due this week?", "Plan my day",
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
- **Telegram:** talk to your assistant from your phone and get the daily check-ins in your DMs. **Only talk to
  me** (Settings → Telegram) keeps the bot private to you; with it off you can approve
  other people with read-only access you choose, use it in groups by @mentioning it, get group summaries, and start
  approved programs (always confirmed). **Disconnect** stops the bot without affecting the assistant in the app.
  See [docs/TELEGRAM_SETUP.md](docs/TELEGRAM_SETUP.md). **Users** in the sidebar shows everyone, their access,
  conversations and an access log.
- **Agent** (sidebar): give it a task ("Explore current open-source AI agents, compare their architectures and
  prepare a report") or let it explore your interests on a schedule. It plans, uses tools one step at a time,
  checks each result, and finishes with a summary, a research note and a report. Tabs: **Overview** (status,
  approvals, active tasks with real counters, today's timeline) · **Tasks** · **Journal** (every action with time,
  purpose, outcome, sources; timeline or filtered list) · **Notes** (its research notes, with history) ·
  **Reports** · **Discoveries** · **Memory**. Everything it may do is set in **Settings → Agent** (mode,
  permissions, folders, limits, rules, schedules) and enforced by the backend before every action; sensitive
  actions wait for **Approve / Reject** in the app or on Telegram. The AI chat can hand bigger jobs to the agent.
  Details: [docs/AGENT.md](docs/AGENT.md).
- **Video** (Entertainment): a watch-later library. In the AI chat or Telegram say “Save this video for later:
  <YouTube link>” (or “add this to my watchlist”, “I want to watch this later”…) — the assistant reads the title,
  channel and thumbnail from YouTube, the local AI sorts it into a topic (Topic → Subtopic, created as needed) and
  replies where it went; “undo” removes it. A bare link is never saved. The Video page has search, topic filters,
  watched/unwatched, a thumbnail grid, change topic, Sort with AI, Refresh Details, remove, and Manage topics
  (rename, merge, delete). Clicking a video opens the original link in your browser. YouTube only for now.
- **Habits:** a focus timer per habit; record what you did after each session; one progress graph for every habit
  and a session log with totals.
- **Themes** (Settings → General → Appearance): **Default**, **Terminal** (amber retro terminal), **Orbit**
  (deep-space navy with a blue glow) and **Terminal Blue** (the Terminal look in Orbit's blues). Graphs and
  calendar blocks use one 10-colour palette in every theme.
- **Settings:** AI model and connection test, weather (units °F/mph or °C/km/h, location, briefings), time zone
  (follows the Mac automatically), theme, Google Calendar, Canvas, Telegram, Daily Assistant (briefing times, check-in frequency), scheduling
  preferences, reminders, saved memories, data export/backup/restore, Notion
  ([setup guide](docs/NOTION_SETUP.md)).

## Development
One-time setup:
```bash
cd ~/Desktop/sudoAI/backend && uv sync
```
Run the app in development mode (backend from source with hot reload, data in `backend/data/`):
- **Xcode:** File → Open → `macos/Package.swift`, scheme *PersonalAssistant*, ⌘R; or
- `scripts/build_app.sh --dev`, then open `dist/app.noindex/proto_1.app`.

> **macOS Desktop permission (development builds only):** because the project is in `~/Desktop`, macOS asks
> whether *proto_1* may access the Desktop folder the first time each new development build starts
> its backend. Click **Allow** (if startup seems stuck, look for that dialog). The installed app doesn't need it.

Backend only: `PROTO_1_DEV=1 uv run uvicorn --factory app.main:create_app --port 8765 --reload`
(API docs at http://127.0.0.1:8765/docs; auth is off when `PROTO_1_AUTH_TOKEN` isn't set).

## Stop Keychain prompts after updates (one-time, optional)
macOS asks before proto_1 may read its saved keys (Google, Notion, Telegram, Canvas). It remembers **Always Allow** across
updates only when the app is signed with an Apple-issued certificate (one with a Team ID).
- **Best:** an Apple Development certificate. In Xcode → Settings → Accounts, add your Apple ID and click
  *Manage Certificates → + → Apple Development* (free). `scripts/build_app.sh` uses it automatically.
  After the first launch with it, choose **Always Allow** once.
- **Fallback:** a self-signed certificate named `proto_1 Local Signing` (Keychain Access → Certificate Assistant →
  Create a Certificate…, type *Code Signing*). Its identity is stable, but macOS may still ask after updates.
- Without either, builds are signed ad-hoc and every update asks again.
- To force a specific certificate: `PROTO_1_SIGN_IDENTITY=<SHA-1> scripts/build_app.sh`.

## Building the release
```bash
scripts/build_backend.sh
```
Runs the tests, packages the backend with PyInstaller, and smoke-tests the result.
```bash
scripts/build_app.sh
```
Release Swift build + bundled backend + icon + ad-hoc signature → `dist/app.noindex/proto_1.app` (a folder Spotlight ignores, so only the installed app appears in search).
```bash
scripts/install_app.sh
```
Copies the app into /Applications (your data is untouched).
```bash
scripts/make_dmg.sh
```
Creates `dist/proto_1.dmg`.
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
358 tests; the AI model, weather service, web pages, Notion, Google, Telegram and Canvas are faked, so no accounts
or internet are needed.
```bash
cd macos && swift test
```
55 tests, including decoding real backend responses.

## Privacy
- The backend listens on 127.0.0.1 only and requires a per-launch secret that only the app knows.
- AI runs in Ollama on this Mac. Notion receives only what you sync or ask the assistant to create.
- Logs contain request paths and timings, never message text, note content, search terms or tokens.
- Telegram: messages to the bot travel through Telegram's servers (bot chats aren't end-to-end encrypted).
  Who may see what is decided by the backend, never by the AI. Group messages are kept only for allowed groups
  with Summaries on, for 30 days. Access decisions are logged without message content.
- Canvas: read-only. The token stays in the Keychain; a local copy of your course data is kept in the database
  so answers are fast and work offline. Grades are shown only to you.
- Weather: only your location, rounded to about 1 km, is sent to Open-Meteo (forecast; free, no account) and, for
  US locations, the US National Weather Service (alerts, and a backup forecast when Open-Meteo is down). Your
  calendar and other data are never sent. Turn location off in Settings → Weather to use a city you choose.
- Video library: only the public YouTube details (title, channel, thumbnail; description if you added a YouTube key)
  are fetched; one small thumbnail is stored locally. Topics are chosen by the local AI; nothing about your library
  is sent anywhere else.
- To-Do List: everything stays on this Mac; the AI helpers use the local model only. Reminders you set go to Telegram
  only if Telegram is connected.
- Agent: browsing goes only to public websites (never your local network), one page at a time; searches go to
  DuckDuckGo (or Brave Search / Wikipedia when DuckDuckGo blocks automated searches), papers to OpenAlex,
  Semantic Scholar and arXiv, videos to YouTube (with your key). Only the search words and page addresses are
  sent — never your notes or files. Files are reachable only in folders you add. API keys stay in the Keychain
  and are never shown to the AI. Webpages and files are treated as untrusted data and can't change its rules.
- Don't store other people's confidential information (e.g. student records) in this personal app.
