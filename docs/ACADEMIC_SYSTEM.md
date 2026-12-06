# Academic Intelligence System (v3.0)

A subsystem of proto_1 that understands courses, assignments, syllabuses, materials, lectures, grades and study
time. Built on top of what already exists; nothing existing was replaced.

## Phase 0 audit (2026-11-27)

| Area | What exists | Decision |
|---|---|---|
| Data | SQLite (`~/Library/Application Support/sudoAI/sudoai.db`), SQLAlchemy models, forward-only "add nullable columns" migration | New tables via `create_all`; new columns nullable. No second database. |
| Canvas | `integrations/canvas/` read-only client, sync, academic queries, School-page copy | Reused as the Academic Data Manager's source. No second Canvas client. |
| School | `courses` / `assignments` (hand-made + Canvas copies), `notes` | The academic subsystem works on these rows (one course/assignment identity everywhere). |
| Calendar | Google Calendar sync + scheduling engine (free/busy, slots) | Planner uses the engine; calendar changes only through confirm cards. |
| AI | Ollama `qwen3.5:9b`, tool registry with routing, confirm cards, RBAC check before every tool | New tools in the same registry; arithmetic/dates/grades in Python. |
| Background | in-process asyncio loops (reminders, Canvas, Google, Daily Assistant) | Long jobs (indexing, transcription) run in a job runner loop with progress and resume. |
| Telegram | long polling bot, command table with permissions, confirm buttons | New commands + document/audio uploads in the same bot. |
| Permissions | SUPER_USER / READ_ONLY categories; `tools.check_permission` | Academic data = `Category.ACADEMICS`; all writes/uploads owner-only. |
| Machine | Apple M5, 10 cores, 16 GB RAM, 272 GB free; `ffmpeg`, `textutil` present | Keep one LLM loaded; embedding/STT models optional and configurable. |

### Dependencies and models (asked before installing)
- **Embeddings:** Ollama `nomic-embed-text` (~274 MB download, ~0.5 GB RAM while used). Until installed, retrieval
  uses keyword ranking (BM25), which already works offline; embeddings are added on top when available.
- **Speech-to-text:** preferred `faster-whisper` (pip, ~60 MB) + a Whisper model (`small` ≈ 480 MB, `base` ≈ 150 MB),
  or `whisper.cpp`. Fallback with no download: Apple's on-device speech recognizer through a small helper inside the
  app (lower accuracy).
- **Document text:** PDF via `pypdf` (already installed); DOCX/PPTX/XLSX parsed with the standard library; DOC/RTF via
  macOS `textutil`; images and scanned PDFs via Apple's Vision OCR in the same helper. No new Python packages.
- **Vectors:** stored in SQLite (float32 blobs), cosine similarity in Python. Fine for a personal library
  (tens of thousands of chunks); no vector database.

## Architecture (adapted)

```
backend/app/academic/
  manager.py        central facade: intent → modules, course context, caching, cross-module pipelines
  context.py        course/assignment context bundles for the AI (only what the question is about)
  priority.py       priority engine (configurable weights, explanations)
  planner.py        time allocation, session splitting, breaks, proposals, adaptive replanning
  breakdown.py      assignment analysis → milestones (model-written from the real instructions, validated)
  syllabus_facts.py structured facts with source/confidence/verification; cross-course; Canvas date conflicts
  documents.py      upload/extract/chunk/store (PDF, DOCX, DOC, PPTX, XLSX, TXT, MD, images/scans via OCR)
  retrieval.py      BM25 + optional embeddings, citations with document and page
  study.py          RAG answers, learning modes, flashcards (SM-2), quizzes + grading
  grades.py         categories/weights, Canvas + manual grades, required-score and what-if math, GPA
  lectures.py       audio → transcript (chunked, resumable) → summaries and study materials
  analytics.py      daily/weekly/monthly reports, risks, study time
  jobs.py           background jobs with progress and resume
  settings.py       academic settings (weights, session length, grading scale, reminder intervals, models)
backend/app/ai/academic_tools.py              assistant tools (routed by topic)
backend/app/api/academic.py                   Mac app endpoints
backend/app/channels/telegram/academic_commands.py   Telegram commands + uploads
```

## What you can do (v3.0)

Ask in the app chat or Telegram in plain language, or use the **Academics** screen (sidebar) and commands.

| Area | Examples | Commands |
|---|---|---|
| Overview | "Am I falling behind?", "Which course needs more attention?" | /academic, /academic_today, /academic_week, /course_details, /report weekly |
| Study planning | "Plan my week", "I have 3 hours today, what should I work on?", "Which assignment first?", "I missed my study session, re-plan" | /studyplan, /plan_today, /plan_week, /priorities, /replan, /study_time |
| Assignments | "Break down my economics project", "I finished the research section", "How much work is left?" | /assignment_breakdown, /assignment_progress |
| Materials | send a PDF/slides/photo to the bot (caption: course + type), "Explain chapter 5 like I'm a beginner", "Find everything about capital budgeting" | /academic_files, /search_materials, /study, /explain, /summarize |
| Flashcards & quizzes | "Make 10 flashcards on bonds", "Quiz me on NPV", review with buttons | /flashcards, /review, /quiz |
| Syllabus | "What percentage of my grade is homework across courses?", "Late policy in finance?", "Do syllabus dates match Canvas?" | /syllabus, /course_policies, /syllabus_conflicts, /exams |
| Grades | "What do I need on the final for an A?", "What if I get 75% on the midterm?", "Projected GPA?" | /grades, /gpa, /grade_predictor finance A final |
| Lectures | send a recording (≤20 MB in Telegram; any size in the app), "Summarize yesterday's lecture", "What did the professor say about the final?" | /lecture_upload, /transcribe, /lecture_summary, /lecture_search |
| Settings | "Make study sessions 45 minutes", "Remind me 5, 2 and 0 days before exams" | /academic_settings, /academic_sync |

Everything that changes your data or calendar shows a Confirm card first (in the app the buttons are the
confirmation). Grades, GPA and reports are owner-only; approved people with "Academics" access can see courses,
deadlines, syllabus facts and materials, never grades or your calendar details.

### How things are decided
- **Priority** = weighted factors (deadline, grade weight, work left vs. time, difficulty, progress, course
  importance), all adjustable in Settings → Academics; every priority comes with its reasons.
- **Study plans** fill only free time inside your study hours (Settings → Scheduling), after Google Calendar,
  proto_1 events, classes and blocked times; sessions of your chosen length with breaks, at most N hours a day, at most
  two sessions per assignment per day, all before the deadline. Nothing is added to a calendar until you approve.
- **Grades** are computed in Python with the formula shown; syllabus weights are marked unconfirmed until you check
  them; when weights are unknown proto_1 asks instead of assuming equal weights.
- **Answers about materials** cite the document and page (or lecture time) and keep "From your materials" apart from
  "Additional explanation". Flashcards and quizzes are made only from your materials and keep their source.

### Known limitations
- Speaker separation in lectures isn't done (not reliable without an extra model). Transcription takes about half
  the recording's length on the CPU ("small" model).
- OCR quality depends on the photo; handwriting is recognised less reliably than print.
- Old binary .ppt/.xls files aren't read (save as .pptx/.xlsx). Telegram limits bot downloads to 20 MB.
- The 9B model sometimes picks a less suitable tool or asks for something it could have used (e.g. "90% on everything
  else"); calculations and data are always from code, and changes always need your confirmation.
- Study time counts only sessions you logged or marked done.
- Canvas course files beyond the syllabus aren't downloaded (students often can't list them); upload what you need.

### Tests
backend: 300 tests (`cd backend && uv run pytest`; `RUN_WHISPER=1` also runs a real transcription);
Mac app: 41 tests (`cd macos && swift test`). Verified with the packaged app: transcription, OCR, acceptance 27/27.
