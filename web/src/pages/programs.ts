// sudoAI's built-in pages, written in OpenUI Lang. Every number comes from a Query (fresh on each visit and every
// minute); buttons run small Mutations and then reload what they changed. The data tools are listed in
// lib/data-tools.json and implemented in backend/app/services/openui/page_data.py.

const overviewDefaults = `{greeting: "", remaining_today: 0, overdue: 0, done_today: 0, week_done: 0, week_total: 0, open_total: 0, week_percent: 0}`;
const habitDefaults = `{habits: [], done: 0, total: 0, percent: 0, best_streak: 0}`;
const goalDefaults = `{goals: [], active: [], active_count: 0, completed_count: 0, titles: [], percents: []}`;

export const overview = `root = Stack([head, kpis, filterRow, mid, charts], "column", "l")
$days = "7"
ov = Query("tasks_overview", {}, ${overviewDefaults}, 60)
hb = Query("habits_today", {}, ${habitDefaults}, 60)
sc = Query("schedule", {days: 1}, {items: [], count: 0, busy_hours: 0}, 300)
td = Query("open_tasks", {view: "today", limit: 8}, {view: "today", count: 0, tasks: []}, 60)
done = Query("tasks_done_by_day", {days: $days}, {labels: [], done: [], total: 0})
hd = Query("habit_daily", {days: $days}, {labels: [], percent: []})
finish = Mutation("complete_task", {id: $taskId})
head = CardHeader(ov.greeting, "Your day at a glance. Everything here updates on its own.")
kpis = OverviewCardBlock([k1, k2, k3, k4], "grid")
k1 = OverviewCardItem("today", IconText(Icon("list-checks"), "info", "s", "Tasks left today"), MetricIndicatorInline("" + ov.remaining_today, "" + ov.done_today + " done"))
k2 = OverviewCardItem("overdue", IconText(Icon("alarm-clock"), ov.overdue > 0 ? "danger" : "success", "s", "Overdue"), MetricIndicatorInline("" + ov.overdue))
k3 = OverviewCardItem("habits", IconText(Icon("flame"), "warning", "s", "Habits today"), MetricIndicatorInline("" + hb.done + " of " + hb.total, "" + hb.percent + "%"))
k4 = OverviewCardItem("week", IconText(Icon("calendar-check"), "success", "s", "This week"), MetricIndicatorInline("" + ov.week_done + " of " + ov.week_total, "" + ov.week_percent + "% done"))
filterRow = Stack([FormControl("Charts show", Select("days", [SelectItem("7", "Last 7 days"), SelectItem("14", "Last 14 days"), SelectItem("30", "Last 30 days")], null, null, $days))], "row", "m")
mid = Stack([scheduleCard, tasksCard], "row", "l", "stretch", "start", true)
scheduleCard = Card([CardHeader("Today’s schedule", "" + sc.count + " items · " + sc.busy_hours + " h busy"), sc.count > 0 ? ListBlock(@Each(sc.items, "i", ListItem(i.title, i.when + (i.location != "" ? " · " + i.location : ""))), "number", "small") : TextContent("Nothing on the calendar today.", "small")])
tasksCard = Card([CardHeader("Due today", "" + td.count + " open"), td.count > 0 ? Table([Col("Task", td.tasks.title), Col("Due", td.tasks.due), Col("", @Each(td.tasks, "t", Button("Done", Action([@Set($taskId, t.id), @Run(finish), @Run(td), @Run(ov), @Run(done)]), "secondary", "normal", "small")), "action")]) : TextContent("Nothing left for today.", "small")])
charts = Stack([doneCard, habitCard], "row", "l", "stretch", "start", true)
doneCard = Card([CardHeader("Tasks finished", "" + done.total + " in this period"), BarChart(done.labels, [Series("Tasks done", done.done)], "grouped", "Day", "Tasks")])
habitCard = Card([CardHeader("Daily habits done", "Share of daily habits ticked off each day"), AreaChart(hd.labels, [Series("Done (%)", hd.percent)], "natural", "Day", "%")])
`;

export const habits = `root = Stack([head, kpis, listCard, filterRow, charts, addCard], "column", "l")
$days = "30"
$newHabit = ""
hb = Query("habits_today", {}, ${habitDefaults}, 60)
rates = Query("habit_rates", {days: $days}, {names: [], percent: []})
daily = Query("habit_daily", {days: $days}, {labels: [], percent: []})
toggle = Mutation("toggle_habit", {id: $habitId})
addHabit = Mutation("add_habit", {name: $newHabit})
head = CardHeader("Habits", "Tick off today’s habits and see how they’re going.")
kpis = OverviewCardBlock([k1, k2, k3], "grid")
k1 = OverviewCardItem("today", IconText(Icon("circle-check"), "success", "s", "Done today"), MetricIndicatorInline("" + hb.done + " of " + hb.total, "" + hb.percent + "%"))
k2 = OverviewCardItem("streak", IconText(Icon("flame"), "warning", "s", "Longest current streak"), MetricIndicatorInline("" + hb.best_streak))
k3 = OverviewCardItem("count", IconText(Icon("repeat"), "info", "s", "Active habits"), MetricIndicatorInline("" + hb.total))
listCard = Card([CardHeader("Today", "Tap a button to tick a habit off, or again to undo."), hb.total > 0 ? Table([Col("Habit", hb.habits.name), Col("Streak", @Each(hb.habits, "h", "" + h.streak + " " + h.streak_unit)), Col("Last 30 days", @Each(hb.habits, "h", "" + h.month_percent + "%")), Col("Today", @Each(hb.habits, "h", Button(h.done_today ? "Done ✓" : "Mark done", Action([@Set($habitId, h.id), @Run(toggle), @Run(hb), @Run(rates), @Run(daily)]), h.done_today ? "secondary" : "primary", "normal", "small")), "action")]) : Callout("info", "No habits yet", "Add your first habit below.")])
filterRow = Stack([FormControl("Charts show", Select("days", [SelectItem("7", "Last 7 days"), SelectItem("30", "Last 30 days")], null, null, $days))], "row", "m")
charts = Stack([rateCard, dayCard], "row", "l", "stretch", "start", true)
rateCard = Card([CardHeader("By habit", "How often each habit was done (%)"), BarChart(rates.names, [Series("Done (%)", rates.percent)], "grouped", "Habit", "%")])
dayCard = Card([CardHeader("By day", "Share of daily habits done each day (%)"), AreaChart(daily.labels, [Series("Done (%)", daily.percent)], "natural", "Day", "%")])
addCard = Card([CardHeader("New habit"), Form("newHabit", Buttons([Button("Add habit", Action([@Run(addHabit), @Run(hb), @Run(rates), @Reset($newHabit)]), "primary")]), [FormControl("Name", Input("name", "e.g. Read 20 minutes", "text", {required: true, maxLength: 200}, $newHabit))])])
`;

export const goals = `root = Stack([head, kpis, listCard, chartCard, addCard, editModal, deleteModal], "column", "l")
$newGoal = ""
$newTarget = ""
$editOpen = false
$deleteOpen = false
gl = Query("goals", {}, ${goalDefaults}, 120)
setProgress = Mutation("set_goal_progress", {id: $goalId, percent: $goalPercent})
addGoal = Mutation("add_goal", {title: $newGoal, target_date: $newTarget})
saveGoal = Mutation("update_goal", {id: $goalId, title: $editTitle, description: $editDesc, target_date: $editTarget})
removeGoal = Mutation("delete_goal", {id: $goalId})
head = CardHeader("Goals", "Track progress toward the things that matter.")
kpis = OverviewCardBlock([k1, k2], "grid")
k1 = OverviewCardItem("active", IconText(Icon("target"), "info", "s", "Active goals"), MetricIndicatorInline("" + gl.active_count))
k2 = OverviewCardItem("done", IconText(Icon("trophy"), "success", "s", "Completed"), MetricIndicatorInline("" + gl.completed_count))
listCard = Card([CardHeader("Your goals", "Nudge progress up as you go."), @Count(gl.goals) > 0 ? Table([Col("Goal", gl.goals.title), Col("Target", @Each(gl.goals, "g", g.target != "" ? g.target : "—")), Col("Progress", @Each(gl.goals, "g", g.completed ? "Done" : "" + g.percent + "%")), Col("", @Each(gl.goals, "g", Buttons([g.completed ? Button("Reopen", Action([@Set($goalId, g.id), @Set($goalPercent, 90), @Run(setProgress), @Run(gl)]), "tertiary", "normal", "small") : Button("+10%", Action([@Set($goalId, g.id), @Set($goalPercent, g.percent + 10), @Run(setProgress), @Run(gl)]), "secondary", "normal", "small"), g.completed ? null : Button("Complete", Action([@Set($goalId, g.id), @Set($goalPercent, 100), @Run(setProgress), @Run(gl)]), "primary", "normal", "small"), Button("Edit", Action([@Set($goalId, g.id), @Set($editTitle, g.title), @Set($editDesc, g.description), @Set($editTarget, g.target_iso), @Set($editOpen, true)]), "tertiary", "normal", "small"), Button("Delete", Action([@Set($goalId, g.id), @Set($deleteTitle, g.title), @Set($deleteOpen, true)]), "tertiary", "destructive", "small")], "row")), "action")]) : Callout("info", "No goals yet", "Add your first goal below.")])
chartCard = gl.active_count > 0 ? Card([CardHeader("Progress", "Active goals (%)"), HorizontalBarChart(gl.titles, [Series("Progress (%)", gl.percents)], "grouped", "Goal", "%")]) : null
addCard = Card([CardHeader("New goal"), Form("newGoal", Buttons([Button("Add goal", Action([@Run(addGoal), @Run(gl), @Reset($newGoal, $newTarget)]), "primary")]), [FormControl("Goal", Input("title", "e.g. Run a 5k", "text", {required: true, maxLength: 300}, $newGoal)), FormControl("Target date (optional)", Input("target", "YYYY-MM-DD", "text", {pattern: "^$|^\\\\d{4}-\\\\d{2}-\\\\d{2}$"}, $newTarget))])])
editModal = Modal("Edit goal", $editOpen, [Form("editGoal", Buttons([Button("Save", Action([@Run(saveGoal), @Run(gl), @Set($editOpen, false)]), "primary"), Button("Cancel", @Set($editOpen, false), "secondary")]), [FormControl("Goal", Input("title", "Goal", "text", {required: true, maxLength: 300}, $editTitle)), FormControl("Notes", Input("description", "Optional", "text", {maxLength: 5000}, $editDesc)), FormControl("Target date", Input("target", "YYYY-MM-DD or empty", "text", {pattern: "^$|^\\\\d{4}-\\\\d{2}-\\\\d{2}$"}, $editTarget))])])
deleteModal = Modal("Delete goal?", $deleteOpen, [TextContent("“" + $deleteTitle + "” will be deleted. This can’t be undone."), Buttons([Button("Delete goal", Action([@Run(removeGoal), @Run(gl), @Set($deleteOpen, false)]), "primary", "destructive"), Button("Cancel", @Set($deleteOpen, false), "secondary")], "row")])
`;

// "Dashboard (OpenUI)": the native Dashboard (macos/.../Features/Dashboard) rebuilt as an OpenUI page, same layout:
// header with actions, four numbers, priorities + insights | today, weather | agent, habits | goals, "Your
// productivity" (7/30/90 days) and the status strip. Its data comes from two page-only reads (backend
// app/services/openui/home.py) that reuse the native Dashboard's own services. sudoai://open/<page> links switch
// the Mac app's sidebar page.
const homeDefaults = `{greeting: "", date: "", summary: "", done_today: "0", focus: "0m", focus_label: "Focus today", habits: "–", habits_percent: 0, free_left: "0m", open_tasks: 0, next: {has: false, id: 0, title: "", reason: "", running: false, label: "", tip: ""}, priorities: [], priority_count: 0, overlooked: [], overlooked_count: 0, priorities_empty: "", today_line: "", overlaps: "", tip: "", schedule_count: 0, upcoming: [], upcoming_count: 0, earlier: [], earlier_count: 0, free_left_text: "", tomorrow: "", insight_source: "", insight_note: "", insights: [], insight_count: 0, weather: {ok: false, title: "", detail: "", place: "", message: ""}, agent: [], agent_count: 0, habit_list: [], habit_count: 0, at_risk: [], at_risk_count: 0, goals: [], goal_count: 0, goals_more: "", status: {ai: "Local AI", telegram: "Telegram"}, updated: ""}`;
const prodDefaults = `{days: 7, focus_has: false, focus_note: "", focus_labels: [], focus_tasks: [], focus_habits: [], tasks_has: false, tasks_note: "", task_labels: [], task_done: [], task_carried: [], time_note: "", time_labels: [], time_hours: [], time_rows: [], work_note: "", work_labels: [], work_hours: [], work_due: [], open_count: 0, open_labels: [], open_values: [], open_note: ""}`;

export const home = `root = Stack([header, metrics, row1, row2, row3, prodHead, prodRow1, timeCard, prodRow2, statusRow, newTaskModal], "column", "l", "stretch")
$range = "7"
$newOpen = false
$newTitle = ""
h = Query("home", {}, ${homeDefaults}, 120)
p = Query("home_productivity", {days: $range}, ${prodDefaults}, 300)
finish = Mutation("complete_task", {id: $taskId})
start = Mutation("start_task", {id: $taskId})
toggle = Mutation("toggle_habit", {id: $habitId})
addTask = Mutation("add_task", {title: $newTitle})
header = Stack([titleBlock, actions], "row", "m", "end", "between")
titleBlock = Stack([CardHeader(h.greeting, h.date), h.summary != "" ? TextContent(h.summary, "small") : null], "column", "xs")
actions = Stack([Button("New Task", @Set($newOpen, true), "secondary", "normal", "small"), Button("Calendar", @OpenUrl("sudoai://open/schedule"), "secondary", "normal", "small"), Button("Ask AI", @OpenUrl("sudoai://open/assistant"), "primary", "normal", "small")], "row", "s")
metrics = OverviewCardBlock([m1, m2, m3, m4], "grid")
m1 = OverviewCardItem("done", IconText(Icon("check"), "success", "s", "Done today"), MetricIndicatorInline(h.done_today))
m2 = OverviewCardItem("focus", IconText(Icon("timer"), "info", "s", h.focus_label), MetricIndicatorInline(h.focus))
m3 = OverviewCardItem("habits", IconText(Icon("flame"), "success", "s", "Habits today"), MetricIndicatorInline(h.habits))
m4 = OverviewCardItem("free", IconText(Icon("clock"), "info", "s", "Free left today"), MetricIndicatorInline(h.free_left))
row1 = Stack([Stack([prioritiesCard, insightsCard], "column", "l"), todayCard], "row", "l", "stretch", "start", true)
prioritiesCard = Card([Stack([IconText(Icon("zap"), "neutral", "s", "Today’s priorities", null, true), Button("To-Do List", @OpenUrl("sudoai://open/tasks"), "tertiary", "normal", "small")], "row", "s", "center", "between"), nextPanel, h.priority_count > 0 ? prioTable : (h.overlooked_count > 0 ? null : TextContent(h.priorities_empty, "small")), h.overlooked_count > 0 ? overlookedTable : null])
nextPanel = h.next.has ? Card([Stack([Stack([TextContent(h.next.label, "small"), TextContent(h.next.title, "small-heavy"), TextContent(h.next.reason, "small")], "column", "xs"), h.next.running ? null : Button("Start", Action([@Set($taskId, h.next.id), @Run(start), @Run(h)]), "primary", "normal", "small")], "row", "m", "center", "between")], "sunk") : null
prioTable = Table([Col("Task", h.priorities.title), Col("Why", @Each(h.priorities, "x", Tag(x.reason, null, "sm", x.tone))), Col("", @Each(h.priorities, "x", Button("Done", Action([@Set($taskId, x.id), @Run(finish), @Run(h)]), "secondary", "normal", "small")), "action")])
overlookedTable = Table([Col("Might be overlooked", h.overlooked.title), Col("Why", h.overlooked.reason), Col("", @Each(h.overlooked, "x", Button("Done", Action([@Set($taskId, x.id), @Run(finish), @Run(h)]), "secondary", "normal", "small")), "action")])
insightsCard = Card([IconText(Icon("sparkles"), "neutral", "s", "Insights", null, true), TextContent(h.insight_source, "small"), h.insight_note != "" ? TextContent(h.insight_note, "small") : null, h.insight_count > 0 ? Stack(@Each(h.insights, "i", TextCallout(i.tone, i.text, i.why)), "column", "s") : TextContent("Nothing stands out yet. Insights appear as your tasks, timers and habits build up.", "small")])
todayCard = Card([Stack([IconText(Icon("calendar"), "neutral", "s", "Today", null, true), Button("Calendar", @OpenUrl("sudoai://open/schedule"), "tertiary", "normal", "small")], "row", "s", "center", "between"), TextContent(h.today_line, "small"), h.overlaps != "" ? Callout("warning", h.overlaps, "") : null, h.tip != "" ? TextContent(h.tip, "small") : null, h.schedule_count == 0 ? TextContent("Nothing scheduled today.", "small") : (h.upcoming_count > 0 ? upcomingTable : TextContent("That’s everything for today.", "small")), h.earlier_count > 0 ? earlierTable : null, h.free_left_text != "" ? TextContent(h.free_left_text, "small") : null, h.tomorrow != "" ? Stack([Separator(), TextContent("Tomorrow: " + h.tomorrow, "small")], "column", "s") : null])
upcomingTable = Table([Col("Coming up", h.upcoming.title), Col("When", h.upcoming.when), Col("", h.upcoming.status)])
earlierTable = Table([Col("Earlier today", h.earlier.title), Col("When", h.earlier.when), Col("", h.earlier.status)])
row2 = Stack([weatherCard, h.agent_count > 0 ? agentCard : null], "row", "l", "stretch", "start", true)
weatherCard = Card([Stack([IconText(Icon("cloud-sun"), "neutral", "s", "Weather", null, true), Button("Settings", @OpenUrl("sudoai://open/settings"), "tertiary", "normal", "small")], "row", "s", "center", "between"), h.weather.ok ? Stack([TextContent(h.weather.title, "large-heavy"), TextContent(h.weather.detail, "small"), TextContent(h.weather.place, "small")], "column", "xs") : TextContent(h.weather.message, "small")])
agentCard = Card([Stack([IconText(Icon("cpu"), "neutral", "s", "Agent activity", null, true), Button("Agent", @OpenUrl("sudoai://open/agent"), "tertiary", "normal", "small")], "row", "s", "center", "between"), Table([Col("Did", h.agent.action), Col("Result", h.agent.outcome), Col("When", h.agent.meta)])])
row3 = Stack([habitsCard, h.goal_count > 0 ? goalsCard : null], "row", "l", "stretch", "start", true)
habitsCard = Card([Stack([IconText(Icon("flame"), "neutral", "s", "Habits", null, true), Button("Habits", @OpenUrl("sudoai://open/habits"), "tertiary", "normal", "small")], "row", "s", "center", "between"), h.at_risk_count > 0 ? Stack(@Each(h.at_risk, "r", TextCallout("warning", r, "")), "column", "xs") : null, h.habit_count > 0 ? habitTable : TextContent("No habits yet.", "small"), h.goal_count == 0 ? Stack([TextContent("No goals yet. Goals you add show their progress and pace here.", "small"), Button("Add a goal", @OpenUrl("sudoai://open/goals"), "tertiary", "normal", "small")], "row", "s", "center", "between") : null])
habitTable = Table([Col("Habit", h.habit_list.name), Col("Streak", h.habit_list.streak), Col("This week", h.habit_list.week), Col("", h.habit_list.week_count), Col("Timer", h.habit_list.timer), Col("Today", @Each(h.habit_list, "x", Button(x.done_today ? "Done ✓" : "Mark done", Action([@Set($habitId, x.id), @Run(toggle), @Run(h)]), x.done_today ? "secondary" : "primary", "normal", "small")), "action")])
goalsCard = Card([Stack([IconText(Icon("target"), "neutral", "s", "Goals", null, true), Button("Goals", @OpenUrl("sudoai://open/goals"), "tertiary", "normal", "small")], "row", "s", "center", "between"), Table([Col("Goal", h.goals.title), Col("Progress", @Each(h.goals, "g", "" + g.percent + "%")), Col("Pace", @Each(h.goals, "g", Tag(g.status, null, "sm", g.status == "Behind pace" ? "warning" : "success"))), Col("Left", h.goals.left)]), h.goals_more != "" ? TextContent(h.goals_more, "small") : null])
prodHead = Stack([Stack([TextContent("Your productivity", "large-heavy"), TextContent("Only real numbers: days without history show no data.", "small")], "column", "xs"), FormControl("Range", Select("range", [SelectItem("7", "7 days"), SelectItem("30", "30 days"), SelectItem("90", "90 days")], null, null, $range))], "row", "m", "end", "between", true)
prodRow1 = Stack([focusCard, tasksCard], "row", "l", "stretch", "start", true)
focusCard = Card([IconText(Icon("timer"), "neutral", "s", "Focus time", null, true), p.focus_has ? Stack([TextContent(p.focus_note, "small"), BarChart(p.focus_labels, [Series("Tasks", p.focus_tasks), Series("Habits", p.focus_habits)], "stacked", "Day", "Hours", 180)], "column", "s") : TextContent("Start a task or habit timer: the time you record shows up here.", "small")])
tasksCard = Card([Stack([IconText(Icon("circle-check"), "neutral", "s", "Tasks", null, true), Button("To-Do List", @OpenUrl("sudoai://open/tasks"), "tertiary", "normal", "small")], "row", "s", "center", "between"), p.tasks_has ? Stack([TextContent(p.tasks_note, "small"), BarChart(p.task_labels, [Series("Done", p.task_done), Series("Carried over", p.task_carried)], "grouped", "Day", "Tasks", 180)], "column", "s") : TextContent("No tasks done or added in this period.", "small")])
timeCard = Card([IconText(Icon("chart-pie"), "neutral", "s", "Where your time goes", null, true), TextContent(p.time_note, "small"), @Count(p.time_rows) > 0 ? Stack([PieChart(p.time_labels, p.time_hours, "donut"), Table([Col("Calendar", p.time_rows.label), Col("Time", p.time_rows.time), Col("Share", p.time_rows.share)])], "row", "xl", "center", "start", true) : TextContent("Nothing on the calendar in this period.", "small")])
prodRow2 = Stack([workloadCard, openCard], "row", "l", "stretch", "start", true)
workloadCard = Card([Stack([IconText(Icon("calendar-clock"), "neutral", "s", "Next 7 days", null, true), Button("Calendar", @OpenUrl("sudoai://open/schedule"), "tertiary", "normal", "small")], "row", "s", "center", "between"), p.work_note != "" ? TextContent(p.work_note, "small") : null, BarChart(p.work_labels, [Series("Scheduled (h)", p.work_hours), Series("Tasks due", p.work_due)], "grouped", "Day", "", 160)])
openCard = Card([Stack([IconText(Icon("inbox"), "neutral", "s", "Open tasks", null, true), Button("To-Do List", @OpenUrl("sudoai://open/tasks"), "tertiary", "normal", "small")], "row", "s", "center", "between"), p.open_count > 0 ? Stack([PieChart(p.open_labels, p.open_values, "donut"), TextContent("" + p.open_count + " open · " + p.open_note, "small")], "column", "s") : TextContent("No open tasks.", "small")])
statusRow = Stack([Stack([Button(h.status.ai, @OpenUrl("sudoai://open/settings"), "tertiary", "normal", "small"), Button(h.status.telegram, @OpenUrl("sudoai://open/settings"), "tertiary", "normal", "small")], "row", "s"), TextContent(h.updated, "small")], "row", "m", "center", "between")
newTaskModal = Modal("New task", $newOpen, [Form("newTask", Buttons([Button("Add task", Action([@Run(addTask), @Run(h), @Reset($newTitle), @Set($newOpen, false)]), "primary"), Button("Cancel", @Set($newOpen, false), "secondary")]), [FormControl("Task", Input("title", "e.g. Email the landlord", "text", {required: true, maxLength: 300}, $newTitle))])])
`;

export const PAGES: Record<string, { title: string; program: string }> = {
  home: { title: "Dashboard (OpenUI)", program: home },
  overview: { title: "Overview", program: overview },
  habits: { title: "Habits", program: habits },
  goals: { title: "Goals", program: goals },
};
