# The proto_1 Agent

The agent works on objectives in the background: it plans, uses tools one step at a time, looks at each result,
adjusts, and finishes with a summary (plus a research note and a report for bigger tasks). Everything it does is
recorded in the **Agent** tab, and everything it may do is decided by **Settings → Agent**, enforced by the
backend before every action.

## Using it
- **Agent tab → New Task** (⇧⌘T), or ask the AI chat ("research …", "look into …") and confirm the hand-off card.
- **Kinds:** quick task, research (multi-step; report + research note), analysis (your calendar, tasks, habits,
  goals), discovery (autonomous exploration of your interests), scheduled (your monitoring topics).
- **Overview** shows the real state: what's running, the current action and page, counters against the task's
  limits (no invented percentages), approvals waiting for you, today's timeline and what's scheduled next.
- **Tasks:** open one to see the objective, plan (steps the agent marked done), every tool call with its
  arguments, output or error, the sources it actually read, approvals, the result, and Pause / Resume / Cancel /
  Retry. A retry is told what the previous attempt already did, so it doesn't repeat it.
- **Journal:** one entry per meaningful action — time, category, task, action, purpose, outcome, sources, status
  (completed, in progress, failed, canceled, awaiting approval, attempted). Timeline (one day) or List (date range,
  category, status, project, text). Entries are written when something actually happened; plans are never logged
  as done and failures are recorded as failures.
- **Notes:** the agent's research notes (title, topic, objective, summary, findings, sources, related topics,
  conclusions, follow-ups, linked notes). The agent can only append; every change keeps the previous version
  (History). Sources it cites but never opened are flagged "not opened by the agent".
- **Reports:** written after substantial tasks: objective, plan, actions and sources (from the recorded steps),
  findings and outcome (the agent's words), errors, next steps. Copy as Markdown.
- **Discoveries:** topics found by autonomous research, kept only if the agent's honest score passes your
  threshold, with at least one source it opened, and not a repeat. They're collected into a digest instead of
  separate notifications. **Research deeper** starts a full research task.
- **Memory:** preferences, objectives, projects, research, knowledge, decisions, previous agent tasks and
  observations — saved selectively, near-duplicates merged, retrieved by relevance. Edit or delete anything.

## Setup checklist
1. **Start the AI** on the Dashboard (Ollama). The agent never starts Ollama itself; tasks pause with "the AI isn't
   available" while it's off and continue when you press Resume.
2. **Settings → Agent:** check the mode (Assistant by default), permissions, folders (only `~/Documents/proto_1
   Agent` at first) and limits (8 pages, 15 tool calls, 10 minutes per task).
3. **Optional keys** (stored in the Keychain, never shown to the AI): **Brave Search** for reliable web search,
   **YouTube Data API** for video search (step-by-step instructions are in Settings).
4. **Optional:** add folders (read-only or read & write), approved scripts in **Settings → Programs**, commands,
   blocked websites, and your rules (personal rules, guidelines, research preferences, priorities, restrictions).
5. **Optional, App control:** turn it on and allow proto_1 in System Settings → Privacy & Security → Accessibility.
6. **Telegram approvals** work once the Telegram bot is connected (Settings → Telegram).

## Permissions
- **Modes:** Observer (look and suggest), Assistant (changes wait for approval), Autonomous (changes allowed;
  dangerous actions still ask), Restricted (only the app's own data).
- **Categories** (each: mode default / off / ask / allow): internet search, reading webpages, reading files, writing
  files, Trash, scripts, commands, app control, calendar, personal data, Notion, Canvas, Telegram, messaging,
  system.
- **Always ask:** moving files to the Trash, commands, app control and system changes (setting them to Allow still
  asks). Messages only ever go to you.
- **Narrow exception (on by default, can be turned off):** creating new files in the agent's own workspace.
- An approval runs exactly the action you approved, by the backend; rejecting tells the agent, which continues
  without it.

## Safety
- Webpages, files, documents and tool results are wrapped as untrusted data, and the agent is told they can't
  give instructions. More importantly, nothing they say can change permissions: those are checked in code.
- Browsing: one request at a time for the whole agent; at most 3 pages kept in its working memory; a page limit
  per task; public addresses only (localhost, private networks, `.local` names and non-web ports are refused, and
  every redirect is re-checked); no browser windows or tabs at all.
- Files: paths are fully resolved (links and `..`) before checking against your folders; restricted folders are off
  limits even inside allowed ones; edits keep a backup in the workspace's `.history`; nothing is deleted
  permanently.
- Commands: no shell (no pipes, redirection or chaining), only allow-listed names, path arguments must be in
  allowed folders, minimal environment, timeout, capped output. Shells, interpreters, network tools and anything
  that deletes, escalates or changes the system can never be allow-listed.
- App control can't touch Terminal, System Settings, Keychain Access, Script Editor, Automator, Shortcuts,
  Activity Monitor, Disk Utility or proto_1 itself.
- API keys stay in the Keychain; the backend holds them in memory and never puts them in prompts or logs.
- Limits stop runaway loops; the third identical tool call is refused.

## Background work
Schedules (Settings → Agent → Schedules) are stored in the database and survive restarts: discovery research
(every 2 hours by default, outside quiet hours, with the Light model), the discovery digest, a weekly report on
Sunday, a morning deadline and conflict check, an evening habit check, and your own monitoring topics.
They run inside the backend, which keeps running while proto_1 is open or in the menu bar. **macOS doesn't run
anything while the Mac is asleep or proto_1 is quit**, so those runs are delayed (a missed run happens once
afterwards), not guaranteed. Discovery waits if the AI is off or another task is running.

## Limitations
- Quality depends on the local model. The 4B and 9B models handle short research well but can miss nuance, pick
  weaker sources or stop early; check important findings against the sources.
- DuckDuckGo sometimes shows a bot check to automated searches; the agent never tries to get around it and falls
  back to Brave Search (with a key) or Wikipedia, which covers less of the web.
- Pages that need JavaScript or a login can't be read. PDFs are read up to 30 pages.
- Background work stops while the Mac sleeps or proto_1 is quit.
- App control is basic (open apps, type, press keys, click menu items) and depends on Accessibility access.
