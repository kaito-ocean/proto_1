// proto_1's built-in pages, written in OpenUI Lang. Every number comes from a Query (fresh on each visit and every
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

export const PAGES: Record<string, { title: string; program: string }> = {
  overview: { title: "Overview", program: overview },
  habits: { title: "Habits", program: habits },
  goals: { title: "Goals", program: goals },
};
