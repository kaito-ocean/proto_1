# Dashboard redesign — audit and draft plan

Status: **draft, waiting for your answers and approval.** No code has been changed.
Every number below comes from reading the code or from read-only row counts of your local database
(I looked only at counts, not at the contents of any records).

---

## 1. The short version

- **About 60 % of what you asked for already exists** somewhere in the app: weather with clothing
  advice, a donut chart, a habit heatmap, weekly task charts, a timer for habits, the agent's activity
  journal and a rule-based "life analysis". The redesign is mostly about **reorganising, filtering and
  presenting** what is already there, not building new systems.
- **The biggest gap is "focus time".** The app can't tell you how many hours you focused on Tuesday:
  the task timer only keeps one running total per task, with no dates. Fixing this needs one new,
  additive database table. Nothing existing changes.
- **The second gap is history.** Your data starts on 27 Nov 2026: 17 tasks, 6 habit check-ins, 9 habit
  timer sessions, 0 goals. A 30- or 90-day trend chart would be **mostly empty for weeks**. I recommend
  charts that say "collecting data — 5 of 14 days" instead of drawing a misleading line.
- **Academic information currently appears on the Dashboard in four places** (listed in section 4). All
  of them can be removed **only from the Dashboard** by filtering in one place, without touching the
  Academics tab, Canvas or any academic data.

---

## 2. How the app is built (in plain language)

| Layer | What it is | Dashboard-relevant parts |
|---|---|---|
| **Mac app** (Swift / SwiftUI) | The window you see. It only *draws* things; it asks the backend for data. | `Features/Dashboard/` (4 files, ~1,350 lines), shared look in `Shared/Theme.swift` + `Shared/Components.swift` |
| **Backend** (Python / FastAPI, runs inside the app) | Does all the calculating and stores everything in a local SQLite database file. | `services/dashboard.py`, `services/analytics.py`, `agent/daily.py`, `integrations/weather/` |
| **Local AI** (Ollama) | Writes text (chat, briefings, suggestions). No cloud AI. | `services/llm/`, used by `task_ai.py`, briefings |
| **Integrations** | Google Calendar (1,922 synced events), Canvas, Notion, Telegram, Open-Meteo weather | Calendar + weather feed the Dashboard |

That split already matches what you asked for: **the backend calculates, the app draws, and Ollama interprets**.
I'll keep it that way.

---

## 3. What the Dashboard shows today

From top to bottom (`DashboardView.swift`):

1. **Header**: greeting, date, buttons for New Task, Calendar and **Ask AI**.
2. **Six number tiles**: open tasks, due today, overdue, habits today, free time left, done this week (with a trend against last week).
3. **Weather card**: full report with hourly row, alerts, "what to wear" and notes about your events.
4. **Today** (timeline of today's schedule) + **Needs attention** (up to 5 urgent or soon-due tasks, which you can tick off).
5. **Busy hours** (bar chart of scheduled hours this week) · **Tasks done** (bars per day) · **Open tasks** (donut by priority).
6. **Habits today** · **Habit streaks** (5-week heatmap) · **Goals**.
7. **Where your time goes**: donut of calendar time by activity, today or this week.
8. **Upcoming deadlines** (academic) · **AI assistant** (pick, start or stop the Ollama model) · **Telegram bot** (on/off switch).

Problems with it today:
- **No clear "what do I do now?"** Twelve cards all have the same weight, and the priorities card is half-width.
- **Some cards are controls, not information**: the AI model switcher and the Telegram switch belong in Settings.
- **"Busy hours" is easy to misread as productivity.** It counts *scheduled calendar time*, sleep included.
- **Bug found:** the *Overdue* tile counts a date-only task (no time set) as overdue on the day it's due. The To-Do
  List already handles this correctly; the Dashboard uses older code (`services/dashboard.py`).
- It reloads 7 requests every 2 minutes. That's fine today, but a redesign should load **one** combined request.
- One layout for every window size: rows of 3 fixed cards that get cramped in a narrow window.

---

## 4. Where academic information appears on the Dashboard (all to be removed from the Dashboard only)

| # | Where | Source | Dashboard-only fix |
|---|---|---|---|
| 1 | "Upcoming deadlines" card (assignments) | `TodaySummary.assignments` | Remove the card and the field from the dashboard response |
| 2 | "Today" timeline and free time include **classes** and **Canvas events** | `schedule_svc.get_schedule` items of kind `class` / `canvas`, or with a `course_id` | Filter them out of what's *shown* (see question about free time) |
| 3 | "Where your time goes" has a **Classes** slice | `analytics.time_breakdown` | Dashboard version leaves out class and Canvas items |
| 4 | Weekly analytics and the agent's life analysis count **assignments completed and deadlines** | `analytics.week_report`, `agent/daily.analyze` (reads `Assignment`) | Dashboard version skips assignments; the agent's own analysis stays as it is |

Also: tasks linked to a course (`course_id`) — **you have none today**, but the Dashboard will filter them in
case Canvas-generated tasks appear later. The AI insights prompt will get **only non-academic data**, so
Ollama can't mention school even by accident (it can't talk about what it never sees).

**How I'll guarantee this:** one backend function, `dashboard_safe(...)`, that every Dashboard number goes through,
plus automated tests that create a course, a class, an assignment and a Canvas event and then check that none of
them appear anywhere in the Dashboard response. The Academics tab, Canvas sync and academic tables are not touched.

---

## 5. Data: what exists, what's missing

| Needed for | Exists? | Notes |
|---|---|---|
| Task created / completed dates | ✅ `created_at`, `completed_at` | Enough for "completed per day" and completion trends |
| Task estimates | ⚠️ column exists, used on 2 of 17 tasks | "Estimated time" will often be blank; I'll show it only when set |
| **Actual time per task, per day** | ❌ | Only a running total (`tracked_seconds`). **Needs a new `focus_sessions` table** (one row per timer start→stop) |
| Task status changes, "carried over" | ❌ partly | No history of due-date moves. Can be computed honestly as "was open at the end of a day it was due" once we keep a small daily snapshot |
| Habit check-ins | ✅ `habit_logs` | Heatmap, streaks, consistency all possible |
| Habit timer sessions | ✅ `habit_sessions` (real start, end, paused time) | Accurate. Already excludes pauses; never assumes time was spent |
| Calendar (planned time) | ✅ Google + local events | Free time, conflicts, next event, time allocation by calendar or activity |
| Weather | ✅ Open-Meteo (free, no key), location from Location Services or a manual place | Current, hourly, high/low, rain chance, alerts, clothing advice, notes for your events |
| Agent activity | ✅ `agent_journal` (291 entries since 30 Nov) with real status | Preview = the last 5 entries. No new logging needed |
| Rule-based insights | ✅ `agent/daily.analyze` (conflicts, overload, free time, habits behind, goals) | Reuse, minus the academic parts |
| Daily summaries over time | ❌ | Optional `daily_snapshots` table written once a night: makes 90-day trends fast and lets "carried over" be counted honestly |
| Goals | ✅ table, but **0 goals** | Card must have a good empty state, or be hidden until you add one |

**Important about macOS Weather:** Apple doesn't let other apps read the Weather app's data. The official route
(WeatherKit) needs a paid Apple developer membership and app signing. The app already uses **Open-Meteo**
(free, no account, reliable, used by many apps), so I recommend keeping it.

**New tables (both additive, so nothing existing changes):**
- `focus_sessions`: task id, start, end, active seconds. Written whenever the existing task timer
  starts or stops. Existing totals stay exactly as they are.
- `daily_snapshots` (optional): one row per day with open, due, completed and carried-over counts,
  focus minutes and habit completion. Written once a day by one of the backend's existing background loops
  (it already runs several: reminders, calendar sync, assistant, agent scheduler).

From then on the app keeps this history; nothing can be filled in for the past. Past *calendar* and
*completion* history is still usable, because it's already stored.

---

## 6. My challenges to the brief

1. **"Focus time" needs a definition before it can be charted.** The app has three possible sources, and they mean
   different things:
   - Task timer: actual work, but you've used it on 2 tasks so far.
   - Habit timer: actual time, e.g. reading or exercise. Is that "focus"?
   - Calendar blocks: *planned*, not done.

   I suggest showing **"Tracked time" (timers only, real data)** and never mixing in planned calendar time.
   Planned time can sit beside it as a separate, clearly labelled line.
2. **Hiding classes from free time would make free time wrong.** If you have class from 10 to 12 and I hide it,
   the Dashboard would say you're free at 11. I suggest still *counting* class time as busy, but showing it only
   as a neutral grey **"Busy"** block with no course name. (Question 2 below.)
3. **30- and 90-day views will be mostly empty for a while.** I recommend that the 30/90 options only switch on
   once there is that much data, with an honest "collecting data" state until then.
4. **AI insights shouldn't run on every redraw.** Proposal: they're generated by Ollama once a day (and when you
   press *Refresh*), from a fact sheet the backend has already computed. Every insight shows **"Why: …"** with
   the numbers behind it. If Ollama is off, the rule-based insights still show, labelled as such.
5. **Purple for AI is a new colour meaning.** The design system allows only success/warning/danger/info as meaning
   colours. I'd add one documented token, `Theme.ai` (purple), used only for AI-made content.
6. **The Dashboard isn't the place for switches.** Moving the AI-model picker and the Telegram toggle into a small
   **status strip** ("Ollama · llama3 running · Telegram on") keeps them one click away without taking two cards.
   Nothing is removed. (Question 4.)
7. **"Light and dark mode"**: the app already has themes (Default, Terminal) and follows macOS appearance. I'll make sure
   every new card and chart uses theme tokens, so all themes keep working. That's no extra work.

---

## 7. Extra charts and metrics I'd suggest

| Idea | Shows | Why it's useful | Data needed | Priority |
|---|---|---|---|---|
| **Day timeline with "now" and gaps** (exists, improve) | Today's events as a strip, free gaps highlighted | You see *when* you're free at a glance, not just how much | Calendar ✅ | **High** |
| **Next-up countdown** | "Next: Gym in 42 min" | The single most-looked-at fact during a day | Calendar ✅ | **High** |
| **Planned vs. tracked time** (per day) | Two bars: scheduled work time vs. timer time | Shows the gap between plan and reality, without guessing | Calendar ✅ + focus sessions ❌ | High (after Phase 6) |
| **Completion by hour of day** | When during the day you finish tasks | Basis for "you finish more in the morning" | `completed_at` ✅ | Medium (needs ~3 weeks of data) |
| **Overdue age** | How long overdue tasks have been waiting (1d, 3d, 1w+) | Highlights forgotten tasks better than a single number | Tasks ✅ | Medium |
| **Workload forecast, next 7 days** | Busy hours + tasks due per day ahead | Spots a heavy Thursday *before* it happens | Calendar ✅ + tasks ✅ | **High** |
| **Habit consistency (4-week rolling %)** | One small line per habit | Shows whether a habit is getting stronger or fading | Habit logs ✅ | Medium |
| **Habit time this week** (timer habits only) | Minutes recorded vs. target | Reflects *real* recorded sessions, as you asked | Habit sessions ✅ | Medium |
| **Project progress rings** | % done per To-Do project | Ties the Dashboard to the new To-Do projects | Tasks + projects ✅ | Medium |
| **Sleep window** (from your "Sleep Time" events) | Planned bedtime consistency | You plan sleep in the calendar; it's a strong wellbeing signal | Calendar ✅ | Low, optional |
| **Weather × events** (exists in the weather service) | "Rain at 17:00 during your walk" | Practical and already computed | Weather ✅ + calendar ✅ | **High**, cheap |
| **Streak at risk** | "Reading: 6-day streak, not done today" | Actionable, small | Habits ✅ | **High** |

Ideas I'd **skip**: a "productivity score" (one made-up number hides more than it shows), mood tracking (no data source),
and screen-time stats (macOS doesn't allow other apps to read Screen Time).

---

## 8. Proposed layout and order

Ordered by **how often you look at it × how much you can act on it**. Things to act on come first, analytics further
down. In a wide window the top area uses two columns (≈ 60 / 40); below ~1,000 pt it becomes one column, in the same
order.

```
┌───────────────────────────────────────────────────────────────────────────┐
│ A  Good afternoon · Friday 4 Dec       [New Task] [Calendar] [Ask AI ●]   │
│    "3 tasks left, 2 h free after 14:00, rain at 17:00."  (one line)       │
│    ▢ Done today 4   ▢ Tracked 1 h 20 m   ▢ Habits 2/4   ▢ Free left 2 h   │
├──────────────────────────────────────────────┬────────────────────────────┤
│ B  Today's priorities (biggest card)         │ C  Today & next            │
│    ▸ Suggested next action  + why            │    Next: Gym in 42 min     │
│    ☐ Urgent / due soon / in progress         │    Timeline strip w/ gaps  │
│      est. 30 m · tracked 10 m · ▶ timer      │    Conflicts ⚠             │
│    ☐ "You may have overlooked …" (AI, purple)│    Free-time suggestion    │
├──────────────────────────────────────────────┼────────────────────────────┤
│ G  AI insights (3–4, each with "Why")        │ F  Weather                 │
│    Refreshed 08:00 · ↻                       │    Now, high/low, rain %   │
│                                              │    What to wear · alerts   │
├──────────────────────────────────────────────┴────────────────────────────┤
│ E  Habits & goals: today's checklist · streak at risk · heatmap · goals   │
├───────────────────────────────────────────────────────────────────────────┤
│ D  Productivity  [7d | 30d | 90d]                                         │
│    Tracked time per day (vs last period) │ Tasks planned vs done │ Time   │
│    allocation donut │ Workload next 7 days                                │
├───────────────────────────────────────────────────────────────────────────┤
│ H  Agent activity (last 5) → Open Agent   │  Status strip: Ollama · Telegram│
└───────────────────────────────────────────────────────────────────────────┘
```

Why this order:
- **A**: answers "what's happening today" in about 3 seconds. Only 4 numbers; the rest are on the cards below.
- **B and C** sit side by side because together they answer *what to do* and *when*. They are the most actionable.
- **G above the analytics.** Insights are short, interpretive and actionable; charts are for when you want detail.
- **F** goes next to the insights because both are glanceable. It's smaller than today's full-width weather card.
- **E above D.** Habits are a *daily* check, while analytics are looked at *weekly*.
- **D near the bottom.** It's valuable, but it's for reflection, not for the next hour.
- **H last.** It's a preview with a link out.

---

## 9. Phased plan (each phase = its own install, test and commit; nothing removed until its replacement works)

| Phase | What | Risk |
|---|---|---|
| **1 Foundation** | Backend: one `GET /dashboard` endpoint built by a new `DashboardDataService` that reuses the existing services, with the academic filter and tests. Swift: adaptive grid (2 columns ↔ 1 column), new shared components (`MetricChip`, `InsightRow`, `ActivityRow`, `SegmentBar`, `Theme.ai`), documented in DESIGN_SYSTEM.md. Fix the overdue bug. | Low. Additive; the old endpoints stay for the AI tools |
| **2 Daily overview** | Sections A, B, C, with real task interaction (complete, start/stop timer, open in To-Do List) | Low |
| **3 Analytics** | Section D with the 7-day view; 30/90 days switch on when data allows | Low |
| **4 Habits & goals** | Section E, streak at risk, timer-habit minutes from real sessions | Low |
| **5 Weather, AI, agent** | Compact weather (reusing the existing report), Ollama insights (daily, cached, "Why"), agent preview, status strip | Medium: AI quality. Rules are the fallback |
| **6 History** | `focus_sessions` + `daily_snapshots` tables (additive), task timer writes sessions, then tracked-time charts | Medium: database change. Additive only, backup first (the app already has `services/backup.py`), tests |
| **7 Polish & test** | The full checklist from your brief, all themes, narrow and wide windows, Ollama off, network off | — |

**Suggestion:** move Phase 6 **before** Phase 3. Then focus time starts collecting real history while I build the
other sections, so the charts have something to show sooner.

What stays untouched: Academics tab and data, Canvas, Notion, Telegram, Agent tab, To-Do List, Calendar, navigation.

**Status (4 Dec 2026): all phases built, installed and committed**, in the order history → overview → habits →
insights → analytics → polish. Phase 7 checks: dark and light mode, a narrow (900 pt) and a wide window, the other
tabs (Calendar, To-Do List, Habits, Academics, Agent, Goals), a text sweep of the whole Dashboard for course names,
course codes and school words (none), and load times (about 50–140 ms; around 400 ms while a calendar sync runs).
Ollama off and a failing AI answer are covered by backend tests (rule insights with a note). Not checked live:
the network switched off, and the Terminal / Orbit themes. Found and fixed during testing: calendar events and tasks
titled with a course code (e.g. "FIN2800") reached the Dashboard; they're now anonymous "Busy" time.

---

## 10. Your decisions (answered 4 Dec 2026)

- **Focus time** = real recorded time from **task timers + habit timer sessions**. Planned calendar time is shown
  only as a separate, labelled line.
- **Classes** still count toward busy time for free-time maths, but appear only as a grey **"Busy"** block, with no
  course name and no academic detail.
- **Routine:** morning planning, quick checks through the day, evening review and weekly review. So the top stays
  "today" (A, B, C), the evening review gets a "Done today / tomorrow" emphasis after ~17:00, and the analytics
  (D) default to the 7-day view.
- **Controls:** the AI-model switcher and Telegram switch move into a **small status strip**. Nothing is removed.
- **AI insights:** written by Ollama in the background **morning + evening**, cached, plus a **Refresh** button.
  Rule-based insights show instantly in between.
- **Phase order:** **history first**: focus sessions and daily snapshot come right after the foundation.
- **Goals:** a compact "Add a goal" prompt inside Habits & goals until goals exist.
- **Extra charts: not decided yet** (question skipped). Until you choose, the plan includes only the extras already
  marked High in section 7 and in your original brief (workload next 7 days, streak at risk, weather × events,
  next-up countdown). The others stay out.

**Revised phase order:** 1 Foundation → 2 History (focus sessions, daily snapshot) → 3 Daily overview →
4 Habits & goals → 5 Weather, AI insights, agent preview, status strip → 6 Analytics → 7 Polish & full test.
