// Dashboard 3, written in OpenUI Lang and drawn with dashboard3Library (library.ts). Every value comes from a
// Query: d3_overview (day, tasks, habits, insights, notifications, Agent), d3_weather and d3_analytics, served by
// backend/app/services/openui/dashboard3.py. Buttons run Mutations, then reload what they changed.
//
// Order = importance: who/when and what to do now (masthead, key numbers, alerts), the day itself (timeline),
// then work (tasks | insights), routines and conditions (habits | weather), then the look back (analytics) and
// what the assistant did. Nothing academic appears here.

const overviewDefaults = `{greeting: "", date: "", day_line: "", stats: {done: 0, planned: 0, focus: "0m", focus_sub: "", habits: "–", habits_total: 0, habits_done: 0, free: "0m", next: "–", next_sub: ""}, notifications: [], notification_count: 0, timeline: {from: 7, to: 22, now: 0, blocks: [], free: []}, events: [], event_count: 0, free_rows: [], free_count: 0, tomorrow: "", tasks: [], task_count: 0, open_total: 0, task_summary: "", task_percent: 0, insight_source: "", insight_ai: false, insight_note: "", insights: [], insight_count: 0, habit_days: [], habits: [], habit_count: 0, habit_summary: "", habit_consistency: 0, agent: {working: [], working_count: 0, results: [], result_count: 0, history: [], history_count: 0}, status: {ai: "Local AI", telegram: "Telegram"}, updated: ""}`;
const weatherDefaults = `{ok: false, message: "Loading the forecast…", place: "", temp: "", unit: "", condition: "", symbol: "", high: "", low: "", feels: "", wind: "", rain: "", humidity: "", summary: "", hours: [], changes: [], change_count: 0, wear: [], bring: "", stale: false}`;
const analyticsDefaults = `{days: 7, focus: {total: "0m", delta: "", has: false, note: "", labels: [], tasks: [], habits: []}, tasks: {done: 0, added: 0, open: 0, delta: "", on_time: "", labels: [], completed: [], carried: [], has_carried: false}, time: {busy: "0m", free: "0m", slices: [], has: false}, habits: {rate: "–", has: false, labels: [], percent: []}}`;

export const program = `root = Board([masthead, stats, notices, today, work, routines, analytics, assistant, footer, newTaskModal])
$range = "7"
$newOpen = false
$newTitle = ""
$taskId = 0
$taskAct = "start"
$habitId = 0
$noteId = 0
o = Query("d3_overview", {}, ${overviewDefaults}, 60)
wx = Query("d3_weather", {}, ${weatherDefaults}, 900)
an = Query("d3_analytics", {days: $range}, ${analyticsDefaults}, 600)
taskMut = Mutation("d3_task", {id: $taskId, action: $taskAct})
toggle = Mutation("toggle_habit", {id: $habitId})
dismiss = Mutation("d3_notification_read", {id: $noteId})
refresh = Mutation("d3_refresh_insights", {})
addTask = Mutation("add_task", {title: $newTitle})

masthead = Masthead(o.greeting, o.date, o.day_line, [Act("New task", @Set($newOpen, true), "secondary", "plus"), Act("Calendar", @OpenPage("schedule"), "secondary", "calendar"), Act("Ask AI", @OpenPage("assistant"), "primary", "sparkle")])
stats = StatStrip([statTasks, statFocus, statHabits, statFree, statNext])
statTasks = Stat("Tasks done today", "" + o.stats.done + " of " + o.stats.planned, o.open_total + " open in total", o.task_percent, "accent")
statFocus = Stat("Focus", o.stats.focus, o.stats.focus_sub, -1, "info")
statHabits = Stat("Habits", o.stats.habits, o.habit_count > 0 ? "done today" : "none yet", o.stats.habits_total > 0 ? o.stats.habits_done * 100 / o.stats.habits_total : -1, "success")
statFree = Stat("Free time left", o.stats.free, "today", -1, "neutral")
statNext = Stat("Next event", o.stats.next, o.stats.next_sub, -1, "neutral")
notices = o.notification_count > 0 ? Panel("Notifications", "bell", o.notification_count + " unread", [], @Each(o.notifications, "n", Notice(n.title, n.body, n.time, n.kind, Action([@Set($noteId, n.id), @Run(dismiss), @Run(o)])))) : null

today = Panel("Today", "calendar", o.event_count > 0 ? o.event_count + " events ahead" : "", [Act("Open Calendar", @OpenPage("schedule"), "ghost", "arrow")], [timeline, Columns([upNext, freeTime], "wide-narrow")])
timeline = DayTimeline(o.timeline.from, o.timeline.to, o.timeline.now, o.timeline.blocks, o.timeline.free)
upNext = Group("Coming up", o.event_count > 0 ? @Each(o.events, "e", EventRow(e.title, e.time, e.meta, e.badge, e.color, e.conflict)) : [Empty("Nothing else on the calendar today.", "calendar")], o.tomorrow != "" ? "Tomorrow: " + o.tomorrow : "")
freeTime = Group("Free time ahead", o.free_count > 0 ? @Each(o.free_rows, "f", FreeSlot(f.label, f.time)) : [Empty("No free blocks left today.", "clock")])

work = Columns([tasksPanel, insightsPanel], "wide-narrow")
tasksPanel = Panel("Tasks", "check", o.task_summary, [Act("To-Do List", @OpenPage("tasks"), "ghost", "arrow")], [Meter(o.task_percent), o.task_count > 0 ? Group("Today’s priorities", @Each(o.tasks, "t", TaskRow(t.title, t.reason, t.kind, t.priority, t.estimate, t.spent, t.progress, t.state, Action([@Set($taskId, t.id), @Set($taskAct, "start"), @Run(taskMut), @Run(o)]), Action([@Set($taskId, t.id), @Set($taskAct, "pause"), @Run(taskMut), @Run(o)]), Action([@Set($taskId, t.id), @Set($taskAct, "complete"), @Run(taskMut), @Run(o), @Run(an)])))) : Empty("Nothing urgent today. Nice work.", "check")])
insightsPanel = Panel("Insights", "sparkle", o.insight_source, [Act(refresh.status == "loading" ? "Asking the local AI…" : "Refresh", Action([@Run(refresh), @Run(o)]), "ghost", "refresh")], [o.insight_note != "" ? Note(o.insight_note) : null, o.insight_count > 0 ? Group("Worth knowing", @Each(o.insights, "i", Insight(i.kind, i.text, i.why))) : Empty("Nothing stands out yet. Insights appear as your tasks, timers and habits build up.", "sparkle")], "ai")

routines = Columns([habitsPanel, weatherPanel], "wide-narrow")
habitsPanel = Panel("Habits", "flame", o.habit_summary, [Act("Habits", @OpenPage("habits"), "ghost", "arrow")], [o.habit_count > 0 ? HabitTable(o.habit_days, @Each(o.habits, "h", HabitRow(h.name, h.marks, h.streak, h.unit, h.rate, h.done, h.risk, Action([@Set($habitId, h.id), @Run(toggle), @Run(o)])))) : Empty("No habits yet. Add one on the Habits page.", "flame")])
weatherPanel = Panel("Weather", "drop", wx.ok ? wx.summary : "", [], wx.ok ? [WeatherNow(wx.temp, wx.condition, wx.place, wx.high, wx.low, wx.feels, wx.wind, wx.rain, wx.humidity, wx.stale), Hourly(wx.hours), wx.change_count > 0 ? Group("Changes to prepare for", @Each(wx.changes, "c", Advice(c.text, c.severity == "warning" ? "warning" : "info"))) : null, Group("What to wear", @Each(wx.wear, "w", Advice(w, "neutral", "shirt")), "From the forecast"), wx.bring != "" ? Note("Bring: " + wx.bring) : null] : [Empty(wx.message, "drop"), Act("Weather settings", @OpenPage("settings"), "secondary")])

analytics = Panel("Productivity", "up", "Last " + an.days + " days", [Segments("Time range", [Segment("7 days", $range == "7", @Set($range, "7")), Segment("30 days", $range == "30", @Set($range, "30")), Segment("90 days", $range == "90", @Set($range, "90"))])], [Columns([focusFig, tasksFig], "even"), Columns([timeFig, habitFig], "even")])
focusFig = Figure("Focus time", an.focus.total, an.focus.delta != "" ? an.focus.delta : an.focus.note, [an.focus.has ? BarChart(an.focus.labels, [Series("Tasks", an.focus.tasks), Series("Habits", an.focus.habits)], "stacked", null, null, 160) : Empty("Start a task or habit timer: recorded time shows up here.", "clock")])
tasksFig = Figure("Tasks completed", "" + an.tasks.done, an.tasks.delta + (an.tasks.on_time != "" ? " · " + an.tasks.on_time : "") + " · " + an.tasks.added + " added", [BarChart(an.tasks.labels, an.tasks.has_carried ? [Series("Done", an.tasks.completed), Series("Carried over", an.tasks.carried)] : [Series("Done", an.tasks.completed)], "grouped", null, null, 160)])
timeFig = Figure("Where your time went", an.time.busy, "on the calendar", [an.time.has ? SplitBar(an.time.slices) : Empty("Nothing on the calendar in this period.", "calendar")])
habitFig = Figure("Habit consistency", an.habits.rate, "of daily habits done", [an.habits.has ? AreaChart(an.habits.labels, [Series("Done (%)", an.habits.percent)], "natural", null, null, 160) : Empty("No daily habits yet.", "flame")])

assistant = Panel("Assistant activity", "cpu", "Your local Agent", [Act("Agent", @OpenPage("agent"), "ghost", "arrow")], [Columns([working, finished], "even"), o.agent.history_count > 0 ? Group("Recent actions", @Each(o.agent.history, "x", Activity(x.action, x.outcome, x.category + " · " + x.time, x.status))) : null], "ai")
working = Group("Working now", o.agent.working_count > 0 ? @Each(o.agent.working, "w", Activity(w.title, w.detail, w.time, w.status, w.progress, w.steps)) : [Empty("Nothing running right now.", "cpu")])
finished = Group("Finished", o.agent.result_count > 0 ? @Each(o.agent.results, "r", Activity(r.title, r.summary, r.time, r.status)) : [Empty("No finished Agent tasks yet.", "check")])

footer = Footer([o.status.ai, o.status.telegram], o.updated)
newTaskModal = Modal("New task", $newOpen, [Form("newTask", Buttons([Button("Add task", Action([@Run(addTask), @Run(o), @Reset($newTitle), @Set($newOpen, false)]), "primary"), Button("Cancel", @Set($newOpen, false), "secondary")]), [FormControl("Task", Input("title", "e.g. Email the landlord", "text", {required: true, maxLength: 300}, $newTitle))])])
`;
