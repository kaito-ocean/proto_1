# Canvas LMS — setup and use (v2.1)

proto_1 can **read** your Canvas courses, assignments, deadlines, calendar and syllabuses so the assistant can
answer questions about them and plan your study time. It is **read-only**: it never submits work, changes
submissions or grades, enrolls you, messages instructors or edits course content.

## 1. Get your Canvas address and access token

1. Open Canvas in your browser and note the address at the top, e.g. `https://yourschool.instructure.com`
   (only this first part; not a link to a course page).
2. In Canvas: **Account → Settings**, scroll to **Approved Integrations**, click **+ New Access Token**.
3. Purpose: `proto_1 (read-only)`. Optionally set an expiry date (you'll need a new token after it).
4. Click **Generate Token** and copy it right away; Canvas shows it only once.

Some schools turn off personal access tokens. If you don't see **+ New Access Token**, ask your school's IT/Canvas
support whether personal tokens are allowed; the integration is built so a school-issued OAuth key can be added later.

> Treat the token like a password: it can read everything your Canvas account can. Paste it only into proto_1's
> Settings, never into a chat (including with the assistant or in Telegram), an email or a file in the project.

## 2. Connect it in proto_1

**Settings → Canvas LMS** → enter the address and paste the token → **Save & Test**.
proto_1 checks the token with Canvas, saves it in your **macOS Keychain**, and runs the first sync.

- **Sync Now** refreshes assignments, deadlines and calendar events; **Refresh Syllabuses** also re-reads every
  syllabus. **Test Connection** checks the token.
- **Sync automatically every** sets the interval (default 30 minutes). Syllabuses refresh weekly unless you ask.
- **Remove…** deletes the token from the Keychain (optionally also the synced data). To fully revoke access,
  also delete the token in Canvas → Account → Settings.

For running the backend on its own (development), `backend/.env` may contain `CANVAS_BASE_URL` and
`CANVAS_API_TOKEN` (and optionally `CANVAS_SYNC_MINUTES`, `CANVAS_SYLLABUS_HOURS`). `.env` is git-ignored.

## 3. Your Canvas work on the School page

With **Copy courses and assignments into the School page** on (Settings → Canvas LMS, on by default), every sync
copies your Canvas courses and assignments onto the School page, marked **Canvas**. They then also appear on the
dashboard, in reminders and in week planning.

- A School course you already made with the same name (or course code) is linked, not duplicated; your
  description and class times are kept.
- You (or the assistant, after you confirm) can edit them. Your edit stays until Canvas itself changes that field;
  e.g. if the teacher moves a deadline, the new date replaces yours.
- Work you submitted in Canvas is ticked off automatically. Nothing is ever un-ticked.
- Removed in Canvas: deleted from School only if you never edited or completed it. Finished courses are archived.
- Work due more than 2 weeks ago isn't copied in. Past on-paper / in-class items are ticked off automatically
  (Canvas can't tell whether you handed them in).
- Deleting a Canvas item from the School page (or asking the assistant to) removes it from proto_1 only; it stays
  in Canvas and isn't copied back.
- Priority and weekly class times are yours; Canvas doesn't set them. Ask the assistant e.g. "My finance class is
  Mondays and Wednesdays 1–2:15 in Hall B" and confirm the card.
- Editing on the School page changes proto_1 only, never Canvas. Removing the Canvas token keeps these School items.

**Show Canvas classes and exams in my schedule** (on by default): Canvas calendar events appear in Calendar and
count as busy time, so "Am I free Wednesday afternoon?" takes them into account. Events that are also in your
Google Calendar aren't counted twice.

## 4. Ask about it

In the app's chat or in Telegram, for example:
"What assignments do I have this week?", "What should I work on today?", "When is my next exam?",
"Which assignments have I not submitted?", "What percentage of my grade comes from exams in accounting?",
"What is the late policy for finance?", "Summarize my accounting syllabus", "Create a study schedule for next week",
"How much time should I dedicate to each course?".

Answers always come from the last sync and name the course and date. Syllabus answers quote the syllabus; if
something isn't in it, the assistant says so instead of guessing. Study sessions are only added to your calendar
after you confirm them; Canvas items are never added to Google Calendar automatically.

### Telegram commands

| Command | Shows | Who |
|---|---|---|
| `/courses` | active courses and instructors | you, and people you granted **Academics** |
| `/assignments [days] [course]` | open assignments due soon (default 7 days) | same |
| `/deadlines [days]` | open deadlines grouped by day (default 14 days) | same |
| `/overdue` | past due and not submitted | same |
| `/schedule` | academic events for the next 7 days | same |
| `/exams` | upcoming exams and quizzes (+ dates mentioned in syllabuses) | same |
| `/syllabus [course] [topic]` | syllabus overview or a topic, e.g. `/syllabus accounting late policy` | same |
| `/canvas_sync` | sync now | you only |
| `/canvas_status` | connection, last sync, counts | you only |

Grades and scores are shown only to you, and only in the Mac app or your private Telegram chat.

## 5. How statuses are decided

| Status | Rule |
|---|---|
| graded | Canvas reports a score/grade or "graded" |
| submitted | Canvas reports a submission |
| overdue | Canvas marks it *missing*, or the due date passed with no submission and it is submitted online |
| not submitted through Canvas | on paper / in class / no submission / external tool: never called overdue |
| no due date | never called overdue |
| status not available | Canvas sent no submission information |

## 6. Known limitations
- **Class meeting times** are only known if your school publishes them as Canvas calendar events. If not, proto_1
  says so (it never guesses a timetable); you can add class times on the School screen.
- **Exams** are recognised from titles (exam, midterm, final, quiz) and Canvas quizzes. An exam named differently
  is listed as a normal event/assignment.
- **Syllabus files**: PDF, Word (.docx), HTML and text files are read. Scanned PDFs (images only) and old .doc
  files can't be read; proto_1 says so and links the file.
- **Time estimates** for planning are rough: by type (exam 3 h, project 4 h, quiz 30–60 min) and points.
- Canvas has no "changed since" filter for assignments, so each sync re-reads each course's assignment list
  (one paged request per course) and only writes what changed.
- Calendar events are synced for 2 weeks back to 4 months ahead.
