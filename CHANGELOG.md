# Changelog

## Unreleased — Dashboard 3
- **Dashboard 3, new under Today:** a personal command centre built from scratch with OpenUI, next to the two
  existing dashboards (both unchanged). Greeting with a live clock and quick actions; five key numbers;
  notifications you can dismiss; today as a timeline with a moving "now" line, overlaps flagged and the free time
  left; tasks with Start / Pause / Done timers; insights from your local AI (Refresh asks it again); habits with this
  week's marks, streaks and a tick; weather with the next 12 hours, changes to prepare for and what to wear (from
  the forecast); productivity for 7/30/90 days (focus time, tasks done vs carried over, where your time went, habit
  consistency); and what the Agent is doing and has finished. Nothing academic appears on it.

## Unreleased — Dashboard (OpenUI)
- **Dashboard (OpenUI), new under Today:** the Dashboard rebuilt with OpenUI, beside the original (which is
  unchanged). Same layout and the same numbers: greeting and actions, four key numbers, today's priorities with
  Start/Done, insights, today's calendar, weather, Agent activity, habits (tick off), goals, "Your productivity" for
  7/30/90 days, and the AI/Telegram status. Its buttons open the app's other pages.
- Web pages and chat now use the native Dashboard's sizes, cards and colours; primary buttons are blue.

## Unreleased — OpenUI web app, phases 2–3: AI Dashboards and Goals
- **AI Dashboards (new, under Today):** describe a dashboard ("my week: tasks done per day and today's tasks with
  Done buttons") and the AI on your Mac builds it once, in a minute or two. After that it opens instantly and always
  shows your latest data, with no AI wait. Ask it to change, or delete it. A built-in **Overview** is always there.
- Dashboards can tick off tasks and habits, set goal progress and add items, but never delete anything.
- **Goals is now an OpenUI page:** progress (+10 %, Complete, Reopen), edit, delete (asks first), a progress chart
  and a quick "New goal" form. Everything updates on its own.
- **Chat:** if the local AI stops mid-answer, you get a clear message instead of a generic error.

## Unreleased — OpenUI web app, phase 1: AI Assistant
- **The AI Assistant page is now the OpenUI web app:** answers come back as live charts, stat rows, cards, tables
  and forms (OpenUI's own components and look), drawn by the AI on your Mac (local Ollama; nothing goes to the cloud).
- Your existing conversations are all there; older answers show as text.
- **Changes still need your OK:** when the AI wants to add, change or delete something, a "waiting for your OK" bar
  appears with Confirm and Reject. Nothing changes until you confirm.
- Links open in your browser; the chat keeps nothing on disk outside sudoAI's own database.
- Other pages are unchanged for now and will move to the web app one by one.

## Unreleased — Every page: interface review fixes
- **Honest loading everywhere:** Chat, Agent, Calendar, To-Do, Habits, Goals, Academics, Notes, Video, Users,
  Reminders and every Settings page say "Loading…" until their data arrives, and show **Try Again** if it can't
  load, instead of "nothing here" or a spinner that never stops.
- **Safer:** deleting schedules, keys, videos, users and reminders asks first and names what will go; saving one
  Agent setting no longer wipes rules or lists you were still typing.
- **VoiceOver and keyboard:** every icon button, time picker, day toggle and repeated row button says what it acts
  on; warnings carry an icon as well as a colour.
- **Clear errors:** each error says what failed and what to do next; plurals read naturally ("1 item", "2 items").
- **Narrow windows:** Settings buttons move to their own row or stack instead of being cut off.

## Unreleased — Dashboard and sidebar: interface review fixes
- **Honest loading:** the Dashboard shows "Loading…" until today's data arrives, instead of "No open tasks" or
  "Nothing scheduled" while it loads; if it can't load, it says so with **Try Again**. Analytics never show another
  range's numbers, and also offer Try Again.
- **Clear errors:** every Dashboard error says what failed and what to do next, and banners have Try Again where it
  helps. VoiceOver reads them out.
- **Readable colours:** the Agent badge, AI purple, info blue and red are readable in Dark mode; earlier events and
  small notes are no longer faded below readable contrast; "Now" is blue, not red.
- **Nothing hidden:** weather alerts show their headline, Agent activity shows what happened, long titles wrap, and
  lists say how many more there are. Habit days use ✓ / × / ○ shapes, not only colours.
- **Keyboard:** the sidebar shows the focus ring on the selected row (no frame around the whole list).
- The weather card reflows in narrow windows; the four numbers go 4 → 2 × 2 → 1; fonts, corners and surfaces use
  the design system everywhere on the Dashboard; the Local AI and Telegram popovers drop their extra frame.

## Unreleased — Fit and finish (Impeccable adapt, colorize, clarify, optimize, animate, layout, polish)
- **Settings** stays a page in the main window; sudoAI › Settings… (⌘,) opens it. The main window keeps room for the Reminders
  panel; To-Do and the weather card fit narrow windows; arrow keys move through the sidebar.
- **Readability:** text on the blue accent, faint text and the success/warning/danger/info colours are easier to
  read, especially in light mode; orange is no longer used just for decoration.
- **VoiceOver:** icon-only buttons, "…" menus, page tabs, switches, sliders, pickers and the AI model tiles all
  have names that say what they do.
- **Faster:** a streaming chat reply no longer redraws the whole conversation; long chats load only what's on
  screen; the Agent page checks the backend in parallel and redraws only on change; live checks slow down while
  sudoAI is in the background.
- **Reduce motion** (System Settings › Accessibility) is respected: slides and bounces become a short fade and
  pulsing icons stay still.
- **Layout:** overview pages stop at 1280 pt and sit centred on big screens; spacing and corners follow the
  design system's scale everywhere.

## Unreleased — Keyboard, VoiceOver and menu bar (Impeccable harden)
- **Keyboard and VoiceOver:** list rows (chats, notes, classes, users, Agent notes/reports, tasks, videos,
  reminders), calendar events and habit history squares can now be reached with Tab and opened with Return or
  Space; VoiceOver reads them as buttons with useful labels (event times, place, clashes; habit day and state).
- **Menu bar:** a Go menu with every page (⌘1–⌘9), File › Create New (⌘N), Settings… in the app menu (⌘,),
  View › Show Sidebar and Show Reminders (⌥⌘R).
- Deleting a subtask step and copying a chat reply no longer need the mouse (shown on keyboard focus, in a
  right-click menu, or as a VoiceOver action).
- **Fix:** the calendar drew events before 6 AM at the wrong time (a 00:00–07:00 block showed as 06:00–13:00) and
  overnight events only on their first day. The week grid now covers the whole day (it still opens at 8 AM) and
  shows each part of an overnight event on its own day.
- **Fix:** ticks in chat checklists were forgotten after restarting the app.

## Unreleased — Telegram: one way to send every message
- Every Telegram message — chat replies, briefings, nudges, check-ins, forwarded reminders and Agent reports — now
  goes through one place, with the same rules: cards (tasks, events, checklists) always show as text lines; charts
  and tables show as text only when no picture could be sent.
- "Research finished" and weekly Agent reports now list their task cards in the message when there's no picture
  (before, they could disappear).
- Forwarded reminders (🔔) show **bold** and lists properly.
- The bell and desktop banners never show card code.

## Unreleased — Fix: Telegram chart missing after a model slip
- A chart reply with one forgotten ")" lost every chart in the block (the next line was read as part of the broken
  one), so Telegram got no picture. A new `name = …` line now ends the statement before it and closes what was
  left open; chart settings written inside the series list ("grouped", axis titles) are picked up.
- The "add the real charts" safety net now also steps in when the reply's block doesn't actually draw a chart.
- Google calendars named after an email address show as "Calendar" in weekly numbers and charts.

## Unreleased — Telegram: real charts when you ask for one
- "Show me a chart of my week" got a text table and no picture: the model ignored the ready-made charts. Now, when
  you ask for a chart (chart, graph, picture, donut…) and a look-up had real charts ready but the reply has none,
  sudoAI adds them itself — in Telegram (as a picture) and in the Mac chat.
- When a picture is sent, the Telegram text no longer repeats the chart numbers or tables (they're in the picture);
  without a picture it still has everything.
- Tables in Telegram text are one aligned block (padded columns, numbers on the right) instead of loose
  "| Mon | 2 |" lines.

## Unreleased — Interactive replies (OpenUI), phase 4: Telegram text and pictures
- **Pictures in Telegram**, drawn by the Mac app itself (so they look exactly like the app's cards and charts,
  without buttons): with the **morning briefing** (today's events, tasks due or overdue), the **evening briefing**
  (tomorrow's events and tasks, tasks done this week), the **weekly report** and **Agent reports** that have cards
  or charts. Settings → Daily Assistant → "Add pictures" switches them off. Needs sudoAI running (it always is when
  the backend is); if a picture can't be drawn, the text still comes.
- **Your private Telegram chat** can now get interactive replies too: cards become plain lines (☐ tasks with due
  time and priority, 📅 events, checklists, tables, chart numbers) and the same cards follow as a picture. Ask for
  "a chart of my week" or "a checklist for…" to get one. Groups and other people still get text only.
- Card code never reaches Telegram or notifications any more; whole-number charts use whole-number steps.

## Unreleased — Fix: a card that stayed on "Building a card…"
- When the model forgot to close its card block (seen with the 4B model on a donut chart, followed by stray
  `</parameter></function></tool_call>` tags), the finished reply kept showing "Building a card…". Finished
  replies now draw whatever the block holds, the stray tags are removed before the reply is saved, and a donut
  written like a bar chart (`PieChart(labels, [Series(…), …])`) is drawn from its series. Earlier replies show too.

## Unreleased — Interactive replies (OpenUI), phase 3: Agent reports and Dashboard insights
- **Dashboard insights** can show what they're about: "Show the tasks" under an overdue-tasks insight opens task
  cards (complete, start a timer), "Show tomorrow" opens tomorrow's events and tasks, "Show the chart" opens a bar
  chart (tasks done or focus hours per day vs last week) or a donut (when tasks get done). The AI only picks what
  to show; the app builds it from your live data, never with anything academic. Nothing to show = no link.
- **Agent reports**: the weekly report now has charts from the real weekly numbers and cards for the tasks due in
  the next 7 days. The agent's own reports can include cards, tables and charts too; when a small model writes
  "TaskCard(3)" in plain words, the app turns it into a real card. Research notes show them as well.
- Telegram and notifications only ever get the text of a report (cards come in phase 4). Copy copies the text.
- Buttons that would ask the AI are hidden outside the chat (there's nobody to ask there).

## Unreleased — Interactive replies (OpenUI), phase 2: tables and charts
- The AI Assistant can now answer with **tables** (OpenUI's `Table` / `Col`: bold header, numbers right-aligned)
  and **charts**: bar (grouped or stacked), line and donut charts with a legend of values and percentages.
  Colours come from the app's 10-colour data palette.
- Numbers are checked before drawing: text like "3.5" becomes a number, missing values are left as gaps (never
  zero), negative pie slices and charts with no numbers are refused. The model is told to use only numbers from
  look-ups or from your message.
- "How was my week?" comes with ready-made charts built from the real weekly numbers (tasks done per day, hours by
  category), so even the small model draws them correctly.

## Unreleased — Interactive replies (OpenUI), phase 1: chat cards and checklists
- The **AI Assistant** can answer with interactive cards, written in a subset of OpenUI Lang
  (github.com/thesysdev/openui, MIT) and drawn natively with the app's own design:
  - **Task cards** (title, due, priority) with Start timer, Mark as done and Open the To-Do List.
  - **Event cards** (time, place) with Open the Calendar.
  - **Checklists** you can tick (kept across restarts) and add to the To-Do List in one go.
  - Headings, boxes and buttons ("Plan my evening" asks the AI; links open in the browser).
- Anything that changes your data (complete, start a timer, add tasks) asks first, and the backend checks it again.
  Cards always show the task's real, current data; ids the model invents are dropped.
- If a card can't be drawn, the reply's text is shown on its own. While a reply streams, "Building a card…" holds
  its place. Copy copies the text without the card code.
- Works with the small local models: task and calendar look-ups tell the model which cards to use, and common
  slips (named arguments, a box around task cards) are tolerated. Telegram replies stay text for now.
- Fix: "I've created a checklist" no longer makes the chat think the AI promised a change it didn't make.

## Unreleased — AI idle mode; Dashboard tweaks
- **Idle mode for the local AI** (Settings → AI, on by default): after 10 minutes without use (adjustable,
  1–240), sudoAI quits Ollama completely (app, server and model), freeing all its memory. It starts again by itself
  when something needs it: a chat, a Telegram message, a scheduled Agent task, insights, note search. The first
  reply after a quiet spell takes a few seconds longer. Status checks never start it; the Dashboard shows
  "Local AI idle". Only an Ollama on this Mac is started or stopped.
- **AI Assistant**: while the AI is idle, a quiet "The local AI is idle. It starts by itself when you send a
  message" line replaces the red "AI unavailable" banner. The status is checked every 15 seconds and right after
  each reply, so the line or banner disappears as soon as the AI is running. The Dashboard's AI chip refreshes with
  the Dashboard.
- Dashboard: **Agent activity** shows the last 7 entries, one line each (full text on hover), filling its card;
  the "N of M done today" line is gone from **Habits** (the count is in the numbers at the top).

## Unreleased — Today card: the whole day
- **Today** lists every timed event of the day: what's left first (the next one with its countdown), then
  "Earlier today", dimmed with a tick, instead of an "N earlier today" count. Up to 8 upcoming and 6 earlier.

## Unreleased — Dashboard redesign, phase 6: productivity analytics
- **Your productivity** section with a **7 / 30 / 90 days** switch (remembered):
  - **Focus time**: timer time per day (tasks and habits), with the previous period only when it's fully known.
  - **Tasks**: done and carried over per day, done vs. the period before, and the share of due tasks done on time.
    "Due" and "carried over" exist only from the day history started; earlier days show as no data, not zero.
  - **Where your time goes**: the calendar over the period by activity (replaces the week-only card).
  - **Next 7 days**: scheduled hours per day with tasks due on top, and the busiest day.
  - **Open tasks** by priority stays. The old "Busy hours" and "Tasks done" week charts are replaced.
- **Fix (no academics on the Dashboard)**: your own calendar events and tasks whose title has one of your course codes
  (e.g. "FIN2800", "COMP 1111 (Lab)") or a course's full name, or words like exam or lecture, now count only as
  anonymous "Busy" time (tasks are left out). Before, only Canvas/class items and course-linked items were caught.
- API: `GET /api/dashboard/productivity?days=7|30|90`.

## Unreleased — Dashboard redesign, phase 5: insights and agent activity
- **Insights** card under Today's priorities: up to four observations from your own data (overdue tasks, tasks
  carried over, habits not logged lately, a busier-than-usual tomorrow, this week vs. the same days last week, focus
  time, when you usually finish tasks, goals behind pace), each with a **Why** line giving the numbers.
- The **local AI** (Ollama) writes them in the morning (after 6 AM) and evening (after 5 PM) in the background, and
  when you press **Refresh**; the result is cached and labelled "Local AI · time". In between, or when the AI is off
  or its answer isn't usable, rule-based insights are shown, labelled "From your data". AI lines that lack a reason,
  show raw field names or mention school are dropped. No academic data goes into the fact sheet.
- **Agent activity**: the Agent's last five journal entries (repeats shown once, your own settings changes and
  anything mentioning school or a course left out), beside the weather, with a link to the Agent tab.
- API: `insights` and `agent_activity` in `GET /api/dashboard`; `POST /api/dashboard/insights/refresh`.

## Unreleased — Dashboard layout: compact habits, time in Today
- **Habits** is one compact card: each habit on one row (check-off, value, streak, timer, edit, this week as seven
  dots, the week count, recorded time, trend), a small 5-week heatmap beside the list, streaks at risk on top, and the
  "Add a goal" line at the bottom while there are no goals.
- **Today** names each event once: no separate "Next:" line or per-event legend. The next event's row shows when it
  starts ("in 1h 8m"), each row shows its length, and under the bar one line gives today's scheduled and free hours
  (hover a block on the bar for its name). Tomorrow shows how many events and when they start.
- **Today** shows where today's 24 hours go right under its bar (same colours); the separate card is now the week
  view only, until the Productivity section replaces it.

## Unreleased — Dashboard redesign, phase 4 (habits and goals)
- **Streak at risk** in Habits today: a daily habit with a streak of 2+ days that isn't done yet today, or a weekly
  habit that can no longer reach its target unless done on every remaining day.
- **Consistency** card (replaces "Habit streaks"): each habit's progress this week (days so far, or times of the
  weekly target), a trend arrow when the last 4 weeks differ from the 4 before by 10 points or more (only when both
  are known: no made-up rates for new habits), recorded timer time this week, and the 5-week heatmap.
- **Goals**: with progress bars, days left and a "Behind pace" badge; with no goals, a one-line "Add a goal" prompt
  instead of an empty card. Goals now come with the Dashboard's single request.

- **Suggested next** at the top of Today's priorities: one task, why it was picked (the To-Do List's "What next"
  rules), and a Start button for its timer.
- **Today's priorities** now say why each task is there: In progress · Overdue · 2 days · Due today 5:00 PM ·
  Due tomorrow · Urgent / High priority. Each task once; tick to complete, ▶ for its timer.
- **Might be overlooked**: at most one task that's important or due this week but hasn't been touched for 7+ days.
- **Today** card: "Now: … until …" / "Next: … in 42 min", a warning when upcoming events overlap, and a tip when a
  real free gap fits the suggested task ("You have 1 h 45 min free from 2:15 PM: a good time for …"). No gap that
  fits, no tip.
- **Tomorrow** preview in the evening (from 5 PM, or once today's events are over): events, the first one, tasks due.
- The summary sentence mentions events left instead of repeating the next event.

- **Focus sessions**: every stretch of a task timer (start → pause, complete, or another task started) is saved with
  its start and end, so focus time can be shown per day. The task's own total is unchanged. Deleting a task keeps
  its sessions; resetting its timer removes them (that time is declared not to count).
- **Focus time = real timer time only**: task-timer stretches + *recorded* habit sessions. Planned calendar time never
  counts; a running timer counts once it stops; time crossing midnight is split between the days.
- **Daily snapshots**: each finished day's numbers are frozen the next day (completed, created, due, carried over,
  open at day end, focus time, daily habits done), from the day tracking started. Earlier days show as "no data",
  never as zero. Course-linked tasks aren't counted.
- Dashboard: a **Focus today** number (hover for tasks vs. habits and whether a timer is running); overdue tasks
  are now in the summary sentence. API: `GET /api/dashboard/focus?days=`, `GET /api/dashboard/history?days=`.
- Database: two new tables (`focus_sessions`, `daily_snapshots`), added automatically; nothing existing changes.

- **No academic information on the Dashboard.** Classes, Canvas items and study/course events show only as a grey
  "Busy" block (they still count as busy time, so free time stays right); course tasks, assignments and the
  "Upcoming deadlines" card are gone from the Dashboard, and weather notes there never mention classes. The Academics
  tab, Canvas and all academic data are unchanged.
- One request for the Dashboard (`GET /api/dashboard`, built by the new dashboard data service) and
  `GET /api/dashboard/time`; the older endpoints the AI tools use are unchanged.
- New order: greeting with a one-line summary and four numbers (done today, due/overdue, habits, free time left),
  then **Today's priorities** beside **Today**, weather, habits and goals, weekly charts, where your time goes.
- Cards sit side by side when there's room and stack in one column in a narrow window.
- The AI-model and Telegram cards became a small status strip at the bottom; each opens the same controls.
- Fixed: the Dashboard counted a task due "today" (no time) as overdue before the day was over.
- Design system: `AdaptiveColumns`, `MetricChip`, `ProgressBar`, `StatusChip`, and `Theme.ai` (purple, AI content only).

## v3.6.0 — 2026-12-02
**To-Do List (replaces Tasks).**
- **Planning → To-Do List**: three parts — navigation (Inbox, Today, Upcoming, All Tasks, Completed, Projects with
  counts), the list, and a details panel. Same task records as before; the AI chat and Telegram use them too.
- **Today**: a slim overview (greeting, tasks left, high priority, overdue, next deadline, done today, week progress,
  tracked time) and sections Overdue · Priorities · Scheduled Today · Anytime Today.
- **Quick add** (⇧⌘N): type naturally — "Finance homework tomorrow 5pm !high #university every week" — with a live
  preview; Enter adds, Esc cancels, Tab moves between fields; date, priority and project can also be picked.
- **Projects** with icon and palette colour (old categories became projects; uncategorised tasks are in Inbox).
  Create, edit, delete — deleting asks to keep the tasks (moved to Inbox) or delete them too.
- **Subtasks** with "3 of 5" progress; finishing the last step completes the task, reopening a step reopens it.
- **Repeating tasks** (daily, weekdays, weekly, monthly, yearly): completing one adds the next.
- **Reminders** (at due time … 1 day before) as notifications on the Mac and Telegram.
- Priorities Low / Normal / High / Urgent: neutral for Normal, orange for High, red only for Urgent and overdue.
- Completion animation, **Undo** for completing, deleting and moving; reopen from Completed; right-click menu
  (priority, due date, move, duplicate, complete, delete); drag to reorder in Inbox, All Tasks and projects.
- Search across titles, notes, projects and tags; filters (priority, due, status); sort (smart, manual, due,
  priority, newest, alphabetical). Upcoming is an agenda grouped by day.
- **AI helpers (local, suggestions only):** Suggest Steps, Suggest Priority (falls back to simple rules when the AI
  is off), What Next?, and Plan My Day (fits today's tasks into free time; "Add to Calendar" creates linked blocks).
- Timer, estimates and time stats moved into the details panel and the overview.
- Chat: tasks can be created in a project, with subtasks, tags, repeats and reminders; new "add subtasks" action;
  "move to Inbox".

## v3.5.0 — 2026-12-02
**Video library (watch later).**
- New **Entertainment → Video** tab: thumbnail grid of saved YouTube videos with search, topic and subtopic filters,
  watched/unwatched, recently added, change topic, Sort with AI, Refresh Details, remove, and topic management
  (rename, merge, delete — videos move to Other, never lost). Clicking a video opens the original link.
- Save from the AI chat or Telegram with a clear request ("Save this video for later: <link>", "add this to my
  watchlist", "save this YouTube video" after sending a link). Duplicates are recognised by video id; "undo" removes
  the last save; bare links aren't saved; non-YouTube links get a clear message.
- Title, channel and thumbnail from YouTube's public oEmbed (no key); description too with a YouTube API key. One
  widescreen thumbnail kept locally. The local AI (Ollama) picks Topic → Subtopic, creating new ones when nothing
  fits; if it's unavailable the video goes to Other. Private/deleted videos and network failures are handled.

## v3.4.0 — 2026-12-02
- **Terminal Blue theme:** the Terminal look in Orbit's deep-space blues.
- **Orbit theme:** deep-space navy with glowing blue, rounded cards with a soft glow, a faint starfield and nebula.
- Schedule colours: green is reserved for free time, blue for sleep.
- **Themes:** Settings → General → Appearance → Theme: Default or **Terminal** — an amber retro-terminal look
  (monospaced text, dashed outlines, square corners, faint CRT scanlines). Built on the design-system tokens, so
  every screen follows; remaining hard-coded colours moved to tokens.
- **Colour rule:** graphs and calendar/schedule blocks use one 10-colour palette (Blue #3478F6, Teal #00A6A6,
  Green #34A853, Amber #F5B800, Orange #FF7A24, Red #F04452, Purple #A855F7, Pink #EC4899, Indigo #6366F1,
  Lime #84CC16), with brighter phosphor versions in Terminal; success/warning/danger/info come from it; calendar
  activities never get red automatically. Grade and habit charts no longer use Swift Charts' own colours.
- Selected rows in every list (Settings pages, classes, notes, chats, users, agent notes/reports) follow the theme.
- Sidebar: the app's own rows (theme-coloured selection, approval badge); groups can't be folded.
- Habits: one Progress graph for all habits; Dashboard Today timeline updates live; text fields in Settings → Agent
  no longer squeezed.

## v3.3.1 — 2026-11-30
**One design system for the whole app** ([docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)).
- Colour tokens with fixed meanings (surfaces, borders, text, accent, success/warning/danger/info, hover/selected),
  dark first with matching Light mode values; cards now sit on a slightly lighter surface with a thin border.
- Type, spacing (4/8/12/16/24/32), corner radius (6/8/12), icon and sheet-width tokens; hard-coded colours, radii
  and paddings replaced across every screen.
- Shared components: page actions row, page tabs, page scroll, stat tiles, status badges, icon buttons, link buttons,
  banners, empty and loading states, search field, list column; button roles (primary / secondary / tertiary).
- Every page uses the same frame: actions row with one primary button on the right, stat tiles, content in cards,
  the same empty/loading/error states. Tasks, Goals, Habits, Academics, Calendar, Agent and the Dashboard aligned;
  list + detail pages (Notes, AI Assistant, Users, Agent notes/reports) share one column width and header.
- Sidebar grouped into Today, Planning, Knowledge and People; Settings pinned at the bottom.
- Fixed: sidebar labels could stay bold after switching pages.
- CLAUDE.md asks future changes to use the design system.

## v3.3.0 — 2026-11-29
**Autonomous agent.**
- **Agent loop:** understands the objective, plans (2–6 steps), calls one tool at a time, observes, adjusts, and
  finishes with a summary; checkpoints after every step so tasks resume after a restart, a pause or an approval;
  hard limits on tool calls, webpages and minutes (default 15 / 8 / 10), then it must report what it has.
  Quick tasks, research (with report and research note), analysis, discovery and scheduled tasks. Uses your Ollama
  model (background work uses the Light model); the model layer is provider-independent.
- **Tools:** web search (DuckDuckGo → Brave Search API or Wikipedia when DuckDuckGo shows a bot check), reading
  pages and PDFs, papers (OpenAlex, Semantic Scholar, arXiv), YouTube (with your API key), files in allowed folders
  (read, search, create, edit with backups, folders, move, Trash), approved scripts and Python scripts (Settings →
  Programs), allow-listed commands without a shell, Mac app control (off by default), research notes, memory, the
  app's tasks/calendar/habits/school/Notion/Canvas tools, and a life analysis (conflicts, overloaded days, free
  time, deadlines, neglected habits, goals).
- **Browsing limits in code:** one request at a time for the whole agent, at most 3 pages kept in memory, a page
  limit per task, public addresses only (local network and odd ports refused, redirects re-checked), current page
  shown live.
- **Permissions (Settings → Agent):** Observer / Assistant / Autonomous / Restricted modes plus 15 categories set to
  default / off / ask / allow; Trash, commands, app control and system changes always ask; messages only to you.
  Folders read-only / read & write / restricted. Approval queue in the app with a badge, and Approve/Reject buttons
  on Telegram. Webpages, files and tool results are wrapped as untrusted data.
- **Agent tab:** Overview, Tasks (details with every tool call, plan, sources, approvals; pause, resume, cancel,
  retry), Journal (timeline by day or filtered list), research Notes (revisions kept), Reports, Discoveries
  (threshold, real sources only, no duplicates, digest instead of separate notifications), Memory (categories,
  importance, dedupe; edit and delete). Search across everything; projects.
- **Background:** stored schedules — discovery (every 2 hours outside quiet hours, adjustable), discovery digest,
  weekly report, morning deadline/conflict check, evening habit check, and your own monitoring topics.
- **Notifications:** priorities, quiet hours (10 PM–7 AM; approvals and urgent deadlines still come through), a
  daily cap.
- **Briefings:** the morning briefing adds conflicts, suggested priorities and recent discoveries; the evening review
  adds where your time went, slipping habits and suggestions.
- **Habits:** focus timer, progress recording and a session log (from v3.2.x).
- **Time zone** follows the Mac automatically (Settings → General).

## v3.2.0 — 2026-11-29
**Weather Intelligence and a choice of AI model.**
- **Weather** (Open-Meteo, with US National Weather Service alerts and backup forecast; no account or key): current
  conditions, 24 hours, 3 days; what to wear, what to bring, changes to prepare for, and warnings for outdoor plans
  and trips in your calendar, for today or tomorrow. Dashboard card (expandable, with loading, error and
  "last forecast" states), **Weather Today** in the morning briefing, **Tomorrow's Weather** in the evening review,
  **Settings → Weather** (units, Mac location rounded to ~1 km or a chosen city, where it appears). Advice comes from
  fixed rules on the real forecast; the AI only rewords one sentence; nothing is guessed when the service is down.
- **Choose the AI model:** Light (`qwen3.5:4b`) or Full (`qwen3.5:9b`) on the dashboard, in the chat and in
  Settings. The dashboard's AI box works while the AI is off, loads the chosen model on Start, shows what's in
  memory, and frees the old model when you switch.
- **Telegram:** "Only talk to me" mode; check-in frequency setting.
- **UI:** dashboard "Where your time goes" by activity; habit grid by week; one colour per calendar activity; bigger
  New/Edit Event sheet with a Duration picker (correct end time); times on every chat message; switches on the
  right everywhere; Kill really stops Ollama; calmer weather alerts and a full-width hourly forecast; calendar week
  view keeps short and back-to-back events readable.
- Fixed three tests that failed at certain times of day.

## v3.1.0 — 2026-11-28
**Major UI upgrade.**
- **Academics** is one section (School merged in): Overview · Classes · Assignments · Study Plan · Materials ·
  Lectures · Flashcards · Grades. Classes are filtered by term (Fall/Winter/Spring/Summer); each class has one
  page with assignments, syllabus & materials, lectures, notes and its grade graph.
- **Fixed:** notes can be created from a class; syllabuses and materials open in the app (PDF viewer or text,
  Open in Preview, Save a Copy); lecture recordings can be played, their notes edited, and they can be deleted.
- **Grade progression graph** from real grades (dates labelled; empty state when there's too little data).
- **Task time tracking:** Start / Pause / Resume / Complete with a live timer that survives restarts;
  estimated vs actual time; statistics (total, average, within estimate, finished on time).
- **Calendar** toolbar as compact icons with tooltips; **Habits** aligned; **Goals** redesigned with progress
  rings and on-track / behind status.
- **Settings** redesigned into categories with a sidebar; **Data & Storage** (export, backups, restore) and
  **Privacy & Security** pages; several settings fixes.
- **Dashboard** redesign with six charts; **AI Assistant** chat polish, live confirm cards and real tables.
- Every delete asks first; the app reopens on the last screen you used.

## v3.0.1 — 2026-11-27
**Faster, lighter chats (app and Telegram).** Measured with qwen3.5:9b: reading the prompt was most of the work.
- The prompt now starts the same way every time (the current time and today's snapshot moved to a note saved with
  each message, hidden in the app), so Ollama reuses its earlier work: follow-ups read in ~0.2 s instead of 4–10 s.
- Far fewer tools per message (e.g. 43 → 17 for "plan my study time"): tighter topic keywords, tools that change
  data offered only when a message asks for a change, at most 22 tools per message.
- Older tool results in the history are shortened; the model stays loaded for 30 minutes between messages.

## v3.0.0 — 2026-11-27
**Academic Intelligence System.** See docs/ACADEMIC_SYSTEM.md.
- Central academic manager with course context; Academics screen (overview, study plan, materials, lectures,
  flashcards, grades) and Settings → Academics; ~35 Telegram commands; ~60 assistant tools, all permission-checked.
- Smart study planner: explained priority scores, sessions in your free study hours with breaks and caps, approval
  before anything goes into the calendar, replanning after missed sessions or changes, study logging, exam readiness.
- Assignment breakdown from real instructions and rubrics, milestones with deadlines, progress tracking, workload.
- Study assistant: PDF, DOCX, PPTX, XLSX, DOC/RTF, text, images and scans (on-device Vision OCR); hybrid keyword +
  embedding search (nomic-embed-text) with page citations; summaries; flashcards with SM-2; practice quizzes graded
  by code (and the model for short answers).
- Grades: Canvas import + manual grades, weighted categories from syllabuses, required-score and what-if maths with
  formulas, semester/cumulative/hypothetical GPA.
- Syllabus intelligence: structured facts with source, section, confidence and verification; AI reading with
  checked quotes; cross-course comparisons; syllabus-vs-Canvas date conflicts.
- Lectures: local faster-whisper transcription (resumable), timestamped search, summaries of what was said.
- Analytics: daily/weekly/monthly reports, risks, course attention; reminder digest at chosen days; Sunday report.
- New dependencies (approved): faster-whisper (+ Whisper "small" model), Ollama nomic-embed-text.

## v2.2.0 — 2026-11-27
**Daily Assistant: works in the background through the day.**
- Morning briefing and evening review at times you set; check-ins every N hours (adjustable, 0.5–12 h) inside a
  window you choose, and the assistant stays silent when there's nothing worth saying.
- Suggestions: study time for close deadlines with nothing planned (Add / Skip), Canvas updates (new work, moved
  deadlines, grades), schedule clashes. Quiet hours, daily limit, pauses suggestions you keep skipping.
- Delivered to the bell, a "Daily assistant" chat, Telegram (with buttons; regular reminders too) and Mac
  notifications. Nothing changes without your OK.
- Menu bar icon; keeps running when the window is closed; open at login. Settings → Daily Assistant.
- Habits can be edited from the Dashboard, the Today list and the cards; the assistant understands "habbit".

## v2.1.0 — 2026-11-27
**Canvas LMS (read-only).**
- Settings → Canvas LMS: school address + personal access token (Keychain), connection test, sync now, interval.
- Local copy of active courses (instructors, dates, current grade), assignments (due dates, submission status,
  scores), calendar events and syllabuses; automatic sync (default 30 min; syllabuses weekly), full pagination,
  rate-limit/outage handling, deadline change tracking, sync history. Separate tables; existing data untouched.
- Syllabus analysis: grading distribution, exams, late/attendance policy, textbooks, objectives, contact, as
  verbatim excerpts; missing topics are reported as not found, never invented.
- Assistant: 5 read-only Canvas tools (courses, assignments, calendar/exams, syllabus, academic workload next to
  Google Calendar). Live-tested with qwen3.5:9b.
- School page: Canvas courses and assignments are copied in after each sync (linked to existing courses, your
  edits kept until Canvas changes a field, submitted work ticked off). The assistant can add and edit School
  courses, including weekly class times (create_course / update_course, always confirmed).
- Polish: week planning estimates time by type and points; one combined "what's due" list (Canvas + your own School
  items) so nothing is counted twice; exams listed before quizzes; shorter course-time notes; PDF and Word
  syllabuses are read (new dependency: pypdf); Canvas classes and exams count as busy time (switchable); old work
  isn't copied into School; deleted Canvas copies stay deleted.
- Assistant can create, edit and delete everything the app manages (14 new tools): habits (incl. undo a check-off),
  goals, School courses and assignments, notes, and sudoAI's own events. Always via Confirm / Delete cards.
- Telegram: /courses /assignments /deadlines /overdue /schedule /exams /syllabus (owner + people granted
  Academics), /canvas_sync /canvas_status (owner). Grades only for the owner in private.

## v2.0.0 — 2026-11-27
**Telegram bot with owner-controlled access.**
- Talk to your assistant in Telegram (long polling: works while the Mac and sudoAI are on; token in Keychain).
- You are the owner (Super User), recognised by your numeric Telegram id; everyone else waits for approval and
  is read-only with deny-by-default categories. The backend checks permissions before every tool call; the AI
  model is never the authority. Owner commands, Approve/Reject/Block buttons, Confirm/Cancel for changes.
- Groups: answers when @mentioned or replied to, by name; group-safe answers only (general knowledge, free/busy),
  separate history per group; groups need your approval unless you added the bot.
- Group summaries: messages kept 30 days for allowed groups with Summaries on; summaries on request.
- Approved programs: start apps or scripts from a list you manage, always confirmed, owner only, no shell.
- Mac app: Users screen (access, conversations, activity, access log), Settings → Telegram and Programs.
- Builds signed with a stable local certificate, so Keychain access survives updates.

## v1.1.0 — 2026-11-27
**Google Calendar.**
- Connect your Google account (secure browser sign-in; access key kept in the Keychain; disconnect anytime).
- Calendar section with Day / Week / Month views of Google events, local events and class times; choose calendars;
  automatic and manual sync; works offline from the last sync.
- Create, edit and delete Google events (repeat, reminders, guests, all-day, this event vs whole series).
- Find time: ranked free slots from your calendars and scheduling preferences (working / study / gym hours,
  blocked times, buffer, available days). Week overview: load, deadlines, whether it fits, suggestions.
- Assistant: understands calendar requests ("gym tomorrow at 6", "how busy am I", "find 2 hours to study",
  "move my dentist to 3", "plan my week"), always via confirm cards, never inventing free time.
- Settings: Google Calendar and Scheduling sections.

## v1.0.0 — 2026-11-26
First complete version of sudoAI.

- **Assistant** (Ollama, local): streaming chat, conversations, Markdown, 21 tools that read your
  data; every change is a Confirm/Cancel card. Memory you can review. Calls you by your name.
- **Dashboard**: greeting, today's schedule and free time, tasks needing attention, habits,
  upcoming assignments, weekly insights.
- **Tasks, Schedule, School, Notes, Habits, Goals**: full create/edit/search; class times from
  courses; overlap highlighting; streaks and habit calendar.
- **Reminders**: assignments due, overdue tasks, events, habits, daily planning (bell icon).
- **Notion**: Keychain token, search, import, database mapping, push sync without duplicates.
- **Mac app**: native SwiftUI, starts and stops its own backend, installs from a DMG.
- **Interface**: one background colour with grey section lines; reminders in a resizable side panel;
  "Create new" in the centre of the top bar; page buttons and search inside each page; editors with
  short labels and hint text; double-clicking the top bar fills the screen; app renamed to sudoAI.
- **v1 polish**: time zone, week start and date format now apply to every screen (not just the
  assistant); reminder count checked once a minute instead of on every screen switch; About
  section with versions, data folder and logs; Settings pinned to the sidebar bottom; larger send
  button; fixed text fields that were hidden in Settings forms.
