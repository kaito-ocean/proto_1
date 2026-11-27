# Academic Intelligence System (v3.0)

A subsystem of sudoAI that understands courses, assignments, syllabuses, materials, lectures, grades and study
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
