# Major UI upgrade — audit and plan (2026-11-28)

## 1. Current structure (short)
- **Mac app** (SwiftUI, `macos/`): sidebar Dashboard · AI Assistant · Calendar · Tasks · School · Academics · Notes · Habits · Goals · Users · Settings. Starts and stops its own backend.
- **Backend** (FastAPI, `backend/app`): REST under `/api`, SQLite (SQLAlchemy), new columns added automatically on start (nullable only). Ollama for AI; Google Calendar, Canvas, Notion and Telegram integrations; files in `~/Library/Application Support/sudoAI` (`documents/`, `lectures/`).
- **Data that matters here:** `tasks` (has `estimated_minutes`, statuses not_started / in_progress / completed, no time tracking), `courses` (`semester` text, filled from Canvas terms), `notes` (optional `course_id`), `academic_documents` (stored copy on disk; Canvas syllabuses saved as text), `lectures` (audio file + transcript document + `summary` = the lecture notes), `grade_entries` (points, `graded_at` = submission or sync time), `goals` (progress 0–1, manual).

## 2. Bugs found (root causes)
| Area | Problem | Root cause |
|---|---|---|
| School · notes | Can't add a note to a class | The class page only *lists* notes; no create control was ever built (`SchoolView.swift:162-173`). The API already supports it. |
| Academics · Materials | Syllabus visible but can't be opened | No endpoint serves a document's file and the row has no open action (`academic.py:95-117`, `AcademicsView.swift:238-254`). Canvas syllabuses are stored as text, not the original PDF. |
| Academics · Lectures | Can't delete recordings or edit notes | No DELETE/PATCH endpoints (only the AI tool can delete); notes (`summary`) shown read-only. Deleting a transcript in Materials leaves the lecture pointing at a missing document. |
| Tasks | Un-checking a task loses "In progress"; every quick edit re-sends the whole task (can overwrite other changes); editor estimate limited to 600 min while the backend allows 1440 | `TasksView.swift:129-131`, `TaskInput` always encodes every field |
| Tasks | A new status value would crash decoding of the task list and dashboard | Strict Swift enum (`Models.swift:12`) |
| Goals | Delete without confirmation and silent errors; un-completing keeps 100%; double-click can create duplicates; empty section headers | `GoalsView.swift`, `services/habits.py:169` |
| Settings | One long form (17 sections); Saved/error message at the top (often off screen); slider/stepper ranges narrower than the backend; Academic "reminder days" lost unless you press Return; some removes clear the Keychain even if the backend call failed; several loads hide errors | `SettingsView.swift` and section files |
| Everywhere | ~12 deletes without confirmation (tasks, events, goals, chats, notes, assignments, memories, programs, tokens…); 3 copies of the same time picker; mixed padding (20/24/28/default), radii and empty states | see audit |
| Habits | Ragged rows: cards of different heights, fixed-width calendar, unaligned metrics and check rows | `HabitsView.swift` |
| Calendar | Text buttons (Week overview, Find time, New event, Today, Calendars) crowd the header | `ScheduleView.swift:76-113` |

## 3. Proposed information architecture (needs your OK)
**Merge School + Academics into one "Academics" section. Keep Notes as its own section, but reachable from every class.**

```
Academics
├── Overview      today's work, deadlines, risks, grade progression graph
├── Classes       term filter (Fall / Winter / Spring / Summer + year) → class page:
│                 info · assignments · syllabus & materials · lectures · notes · grades
├── Assignments   everything due, all classes (today School's "upcoming" + Academics deadlines, once)
├── Study plan
├── Materials     all documents, open in the app
├── Lectures      recordings: play, edit notes, delete
├── Flashcards
└── Grades
Notes (stays in the sidebar)   all notes, search, Notion import; class notes also show on the class page
```

Why this is better:
- School and Academics show the same classes and deadlines twice; one section removes the duplication and one sidebar item.
- A class page becomes the single place for everything about one class.
- Notes stay independent because many notes aren't about a class (and Notion import lives there); a class page shows and creates the *same* notes (no second copy). Lecture notes stay attached to their lecture and get "Save as note" to copy them into Notes if you want.
- No data moves: courses, assignments, notes, documents and lectures keep their tables and links.

Terms use the existing `semester` field (Canvas fills it). The class editor gets a term picker (season + year); "Autumn" from Canvas is shown as Fall. Old terms stay, filterable.

## 4. Implementation order (each step its own commit "Major UI upgrade (n/8): …")
1. **Bugs and safety:** class notes, open syllabuses/materials (PDF inside the app, text documents rendered, "Open in Preview"), lecture delete (with confirmation, removes file and transcript) and lecture notes editing, tolerant task status decoding, goal fixes, confirmation before every delete.
2. **Task time tracking:** statuses Not started · In progress · Paused · Completed; Start / Pause / Resume / Complete; timer from saved timestamps (survives restarts); estimated vs actual on each task; statistics (total time, average, on/over estimate). New nullable columns only.
3. **Academics merge** (architecture above), term filter, grade progression graph from real grade entries (dates labelled; empty state when too little data).
4. **Calendar toolbar** icons with tooltips; **Habits** alignment; **Goals** layout (progress, deadline, "on track / behind").
5. **Settings redesign:** sidebar with General · AI Assistant · Daily assistant & Notifications · Integrations (Google, Canvas, Notion, Telegram) · Academics · Programs · Data & Storage (export to JSON, database backup and restore) · Privacy & Security (stored keys status, Telegram access, access log) · About. Every control keeps its current backend; ranges fixed; errors and "Saved" shown next to the control.
6. **Design consistency:** shared page header, one delete-confirmation helper, one empty state, one time picker, the same padding/radius/button roles everywhere.
7. **Testing:** backend and Swift tests for new endpoints, timer across restart, notes/materials/lectures, term filter, settings; acceptance script; screenshots of each screen.
8. Final report.

## 5. Risks
- **Task status:** older builds can't read "paused". Mitigation: Swift learns the new value first (same release) and decodes unknown values safely.
- **Database:** only new nullable columns and new tables; nothing renamed or dropped; existing data untouched. Backup/restore will copy the database file while the app is idle.
- **Canvas syllabuses** exist only as text today, so they open as formatted text. The original PDF would need downloading from Canvas with your token; that can be added later.
- **Grade dates** are submission or sync dates, not the real grading date; the graph will say so.
- **Navigation change:** School disappears from the sidebar (its content moves into Academics). Old links (notifications, dashboard) will be redirected.
- **Size:** this is several days of normal development; it will land in ~7 commits so each part can be checked.


## 6. Result (implemented 2026-11-28, v3.1.0)
All steps were done in commits "Major UI upgrade (1/7)…(5/7)" plus this report. Tests: 308 backend, 45 Swift,
27/27 acceptance on the installed app; every screen was checked on screen.

**Bugs fixed:** class notes (control added), syllabus/material viewing (new file/text endpoints + in-app viewer),
lecture delete/edit/playback (new endpoints; no orphan files or dangling transcript links), task status
decoding safety and checkbox losing "In progress", goal delete confirmation / reopen progress / double save,
settings ranges, reminder days lost without Return, Keychain cleared on failed removal, wrong weekly numbers
("assignments done", sleep counted on one day, "Google 40h"), chat confirm card not turning green.

**New:** merged Academics with term filter and class pages; grade progression graph; task timer and stats;
Settings categories; data export, backup and restore; Privacy & Security page; confirmation before every delete;
reopening on the last screen.

**Live tests on the installed app:** a task timer kept running across quitting and reopening the app (30 s
counted while closed), pause/resume/complete and stats; a class note created, listed on its class, edited and
deleted; syllabus text opened (24k characters); lecture list with audio; grade history for 8 classes.

**Remaining / notes:** Canvas syllabuses open as text (the original PDF needs downloading from Canvas — a later
step); grade dates are due dates or submission/sync times, not Canvas's grading date; three similar time pickers
in Settings were left as they are (they work; merging them is cosmetic). No new installations are needed.
