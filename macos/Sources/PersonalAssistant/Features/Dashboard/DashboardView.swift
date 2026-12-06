import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSection: (SidebarItem) -> Void

    @State private var summary: DashboardData?   // one request; never contains academic information
    @State private var openTasks: [TaskItem] = []
    @State private var habitDays: [DayCompletion] = []
    @State private var userName: String?
    @State private var telegram: TelegramStatus?
    @State private var telegramBusy = false
    @State private var error: String?
    @State private var editingHabit: Habit?
    @State private var newTask = false
    @State private var showingAI = false
    @State private var showingTelegram = false
    @State private var aiStatus: AIStatus?
    @State private var openInsights: Set<String> = []  // insights whose cards/chart are shown
    @State private var refreshingInsights = false

    var body: some View {
        ScrollView {
            // Most actionable first: today (what to do, when), then weather, habits, and analytics further down.
            // Columns stack into one in a narrow window. No academic information anywhere on this page.
            VStack(alignment: .leading, spacing: Layout.gap) {
                header
                if summary == nil {
                    // Nothing loaded yet: no cards, so none of them can claim "no tasks" or "nothing scheduled".
                    Card {
                        if let error {
                            EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load the Dashboard",
                                       message: error + " It tries again every 2 minutes.",
                                       actionTitle: "Try Again") { Task { await load() } }
                        } else {
                            LoadingState()
                        }
                    }
                } else {
                    if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } }) }
                    cards
                }
            }
            .padding(Layout.page)
            .pageWidth()
        }
        .navigationTitle("Dashboard")
        .sheet(item: $editingHabit) { HabitEditor(habit: $0) { events.dataChanged() } }
        .sheet(isPresented: $newTask) { TaskEditor(task: nil) { events.tasksChanged() } }
        .task(id: events.dataVersion) { await load() }
        .task {  // keep today's data fresh while the Dashboard is open (new events, synced calendars, a new day)
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(120))
                if Task.isCancelled { break }
                await load()
            }
        }
        // Status strip: refreshed when its popovers close (the model or the bot may have been switched there).
        .task(id: showingTelegram) { if !showingTelegram { telegram = try? await api?.get("/telegram/status") } }
        .task(id: showingAI) { if !showingAI { aiStatus = try? await api?.get("/ai/status") } }
    }

    /// Everything below the header, once today's data has loaded.
    @ViewBuilder private var cards: some View {
                TimelineView(.everyMinute) { _ in metrics }  // "Free left" counts down live
                AdaptiveColumns(weights: [3, 2], minColumnWidth: 340) {
                    VStack(spacing: Layout.gap) { prioritiesCard; insightsCard }
                    todayCard
                }
                if summary?.agentActivity.isEmpty == false {
                    AdaptiveColumns(weights: [3, 2], minColumnWidth: 340) { weatherCard; agentCard }
                } else {
                    weatherCard
                }
                if summary?.goals.isEmpty == false {
                    AdaptiveColumns(weights: [3, 2], minColumnWidth: 340) { habitsCard; goalsCard }
                } else {
                    habitsCard
                }
                ProductivitySection(openTasks: openTasks, openSection: openSection)
                statusStrip
    }

    // MARK: Header & numbers

    private var header: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(greeting + (userName.map { ", \($0)" } ?? (isLate ? ", night owl" : "")))
                    .font(.heroTitle)
                Text(AppTime.longDate(.now)).foregroundStyle(.secondary)
                if let line = summaryLine { Text(line).font(.secondaryText).padding(.top, Space.xxs) }
            }
            Spacer()
            HStack(spacing: Space.sm) {
                Button { newTask = true } label: { Label("New Task", systemImage: "plus") }.secondaryAction()
                Button { openSection(.schedule) } label: { Label("Calendar", systemImage: "calendar") }.secondaryAction()
                Button { openSection(.assistant) } label: { Label("Ask AI", systemImage: "sparkles") }.primaryAction()
            }
        }
    }

    /// Today in four numbers. The rest is in the cards below.
    private var metrics: some View {
        let c = summary?.taskCounts
        let habits = summary?.habits ?? []
        let done = habits.filter(\.stats.doneToday).count
        let focus = summary?.focusToday
        // 4 across, then 2 × 2, then 1 per row as the window narrows.
        return LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: Space.md)], spacing: Space.md) {
            MetricChip(value: "\(c?.completedToday ?? 0)", label: "Done today", icon: "checkmark", tint: Theme.success)
            // Real timer time only (task stretches + recorded habit sessions); a running timer counts once it stops.
            MetricChip(value: hours((focus?.totalSeconds ?? 0) / 60),
                       label: focus?.timerRunning == true ? "Focus today · timer on" : "Focus today",
                       icon: "timer", tint: Theme.info)
                .help(focusHelp)
            MetricChip(value: habits.isEmpty ? "–" : "\(done)/\(habits.count)", label: "Habits today", icon: "flame",
                       tint: Theme.success, progress: habits.isEmpty ? nil : Double(done) / Double(habits.count))
            MetricChip(value: hours(freeLeft), label: "Free left today", icon: "clock", tint: Theme.info)
        }
    }

    private var focusHelp: String {
        guard let f = summary?.focusToday else { return "Time recorded with timers today" }
        var text = "Timers today: tasks \(hours(f.taskSeconds / 60)), habits \(hours(f.habitSeconds / 60))."
        if f.timerRunning { text += " A timer is running" + (f.runningTitle.map { " (\($0))" } ?? "") + "; it counts once it stops." }
        return text + " Planned calendar time isn’t counted."
    }

    /// One plain sentence about today, built only from the numbers above (nothing guessed).
    private var summaryLine: String? {
        guard let s = summary else { return nil }
        var parts: [String] = []
        let due = s.taskCounts.dueToday, overdue = s.taskCounts.overdue
        if due > 0 { parts.append("\(due) task\(due == 1 ? "" : "s") due today") }
        if overdue > 0 { parts.append("\(overdue) overdue") }
        let left = s.schedule.filter { $0.startAt > .now && $0.allDay != true && $0.transparent != true }.count
        if left > 0 { parts.append("\(left) event\(left == 1 ? "" : "s") left") }
        if freeLeft >= 30 { parts.append("\(hours(freeLeft)) free") }
        guard !parts.isEmpty else { return nil }
        let line = parts.joined(separator: " · ")
        return line.prefix(1).uppercased() + line.dropFirst() + "."
    }

    // MARK: Insights & Agent

    private var weatherCard: some View {
        WeatherCard(openSettings: {
            UserDefaults.standard.set("Weather", forKey: "settingsPage")
            openSection(.settings)
        })
    }

    /// A few observations from your own data, each with the numbers behind it. The local AI writes them in the
    /// morning and evening (or on Refresh); in between, and whenever the AI is off, they're computed by rules.
    private var insightsCard: some View {
        Card(title: "Insights", icon: "sparkles") {
            let set = summary?.insights
            HStack(spacing: Space.sm) {
                if let set { insightSource(set) }
                Spacer()
                if refreshingInsights {
                    ProgressView().controlSize(.small)
                    Text("Asking the local AI…").font(.captionText).foregroundStyle(.secondary)
                } else {
                    Button { Task { await refreshInsights() } } label: { Label("Refresh", systemImage: "arrow.clockwise") }
                        .buttonStyle(.borderless).font(.captionText)
                        .help("Ask the local AI (Ollama) to look at your data again. Takes up to a minute.")
                }
            }
            if let note = set?.note {
                Label(note, systemImage: "info.circle").font(.captionText).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let items = set?.items, !items.isEmpty {
                VStack(alignment: .leading, spacing: Space.md) {
                    ForEach(items, id: \.self) { insightRow($0) }
                }
            } else if set != nil {
                CardEmpty(icon: "chart.line.uptrend.xyaxis",
                          text: "Nothing stands out yet. Insights appear as your tasks, timers and habits build up.")
            }
        }
    }

    private func insightSource(_ s: InsightSet) -> some View {
        Group {
            if s.source == "ai" {
                let when = s.generatedAt.map { " · \(AppTime.time($0))" } ?? ""
                Label("Local AI" + when, systemImage: "sparkles").foregroundStyle(Theme.ai)
                    .help("Written by \(s.model ?? "your local model") from your data. Each line says why.")
            } else {
                Label("From your data", systemImage: "function").foregroundStyle(.secondary)
                    .help("Calculated from your tasks, timers, habits and calendar. The local AI adds its own in the morning and evening.")
            }
        }
        .font(.captionText)
    }

    private func insightRow(_ i: Insight) -> some View {
        let (icon, color): (String, Color) = switch i.kind {
        case "attention": ("exclamationmark.circle", Theme.warning)
        case "positive": ("arrow.up.right.circle", Theme.success)
        default: ("lightbulb", Theme.info)
        }
        return HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
            Image(systemName: icon).foregroundStyle(color)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(i.text).fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: Layout.readingWidth, alignment: .leading)
                Text("Why: " + i.why).font(.captionText).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: Layout.readingWidth, alignment: .leading)
                if let ui = i.ui {
                    let open = openInsights.contains(i.text)
                    Button {
                        withAnimation(Motion.or(.snappy(duration: 0.25))) { if open { openInsights.remove(i.text) } else { openInsights.insert(i.text) } }
                    } label: {
                        Label(open ? "Hide" : showLabel(i.show), systemImage: open ? "chevron.up" : "chevron.down")
                    }
                    .buttonStyle(.borderless).font(.captionText)
                    if open { OpenUINodeView(node: ui).padding(.top, Space.xxs) }
                }
            }
        }
    }

    private func showLabel(_ show: String?) -> String {
        switch show {
        case "overdue_tasks": "Show Tasks"
        case "due_today": "Show Today’s Tasks"
        case "tomorrow": "Show Tomorrow"
        case "tasks_week", "focus_week", "completion_times": "Show Chart"
        default: "Show"
        }
    }

    private func refreshInsights() async {
        guard let api else { return }
        refreshingInsights = true
        defer { refreshingInsights = false }
        do {
            let s: InsightSet = try await api.post("/dashboard/insights/refresh", [String: String]())
            summary?.insights = s
        } catch {
            self.error = "Couldn’t refresh insights. Check that the local AI is running, then press Refresh. (\(error.localizedDescription))"
        }
    }

    /// What the Agent did lately (its latest journal entries; nothing academic).
    private var agentCard: some View {
        Card(title: "Agent activity", icon: "cpu", fillHeight: true, actionTitle: "Agent", action: { openSection(.agent) }) {
            VStack(alignment: .leading, spacing: Space.sm) {
                ForEach(summary?.agentActivity ?? []) { a in
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Image(systemName: agentIcon(a.status)).foregroundStyle(agentColor(a.status))
                            .help(a.status.replacingOccurrences(of: "_", with: " ").capitalized)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(a.action).lineLimit(2)
                            if let outcome = a.outcome, !outcome.isEmpty {
                                Text(outcome).font(.captionText).foregroundStyle(.secondary).lineLimit(3)
                            }
                            Text("\(a.category.capitalized) · \(a.at.formatted(.relative(presentation: .named)))")
                                .font(.captionText).foregroundStyle(Theme.textMuted)
                        }
                    }
                    .help(a.action + (a.outcome.map { " — \($0)" } ?? ""))
                }
            }
        }
    }

    private func agentIcon(_ status: String) -> String {
        switch status {
        // Outline for finished states; filled only for the one that's active now (design system: icons).
        case "completed": "checkmark.circle"
        case "failed": "xmark.octagon"
        case "in_progress": "circle.dotted.circle.fill"
        case "awaiting_approval": "hand.raised"
        default: "minus.circle"
        }
    }

    private func agentColor(_ status: String) -> Color {
        switch status {
        case "completed": Theme.success
        case "failed": Theme.danger
        case "in_progress", "awaiting_approval": Theme.info
        default: Theme.textMuted
        }
    }

    // MARK: Today

    /// Re-drawn every minute (now-line, "Now", free time left), without waiting for a reload.
    private var todayCard: some View {
        TimelineView(.everyMinute) { _ in todayCardContent }
    }

    private var todayCardContent: some View {
        Card(title: "Today", icon: "calendar", fillHeight: true, actionTitle: "Calendar", action: { openSection(.schedule) }) {
            let items = summary?.schedule ?? []
            // Each event is named once, in the list below; the bar's blocks show their names on hover.
            DayTimeline(items: items, free: summary?.freeSlots ?? [], day: .now)
                .accessibilityHidden(true)  // a picture of the list below, which VoiceOver reads instead
            if let t = summary?.timeToday { timeLegend(t) }
            let overlaps = items.filter { !$0.conflictsWith.isEmpty && $0.endAt > .now && $0.allDay != true }.count
            if overlaps > 0 {
                Label(overlaps == 1 ? "An upcoming event overlaps another" : "\(overlaps) upcoming events overlap",
                      systemImage: "exclamationmark.triangle")
                    .font(.captionText).foregroundStyle(Theme.warning)
            }
            if let tip = summary?.nextAction?.tip {
                Label(tip, systemImage: "lightbulb").font(.captionText).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .help("From your calendar’s free time and the suggested next task")
            }
            // Every timed event today: what's left first (the next one with a countdown), then what's done, dimmed.
            let timed = items.filter { $0.allDay != true }
            let upcoming = timed.filter { $0.endAt > .now }
            let earlier = timed.filter { $0.endAt <= .now }
            if items.isEmpty {
                CardEmpty(icon: "sun.max", text: "Nothing scheduled today.")
            } else {
                VStack(alignment: .leading, spacing: Space.sm) {
                    if upcoming.isEmpty {
                        Label("That’s everything for today.", systemImage: "moon.stars")
                            .font(.secondaryText).foregroundStyle(.secondary)
                    }
                    ForEach(upcoming.prefix(8)) { item in eventRow(item, next: item.id == upcoming.first?.id) }
                    if upcoming.count > 8 {
                        Text("\(upcoming.count - 8) more later today").font(.captionText).foregroundStyle(.secondary)
                    }
                    if !earlier.isEmpty {
                        Overline("Earlier today").padding(.top, Space.xs)
                        if earlier.count > 6 {
                            Text("\(earlier.count - 6) earlier not shown").font(.captionText).foregroundStyle(.secondary)
                        }
                        ForEach(earlier.suffix(6)) { item in eventRow(item, next: false) }
                    }
                }
            }
            HStack {
                Spacer()
                if freeLeft > 0 {
                    Label("\(hours(freeLeft)) free left", systemImage: "circle.fill").font(.captionText).foregroundStyle(Theme.success)
                        .labelStyle(.titleAndIcon)
                }
            }
            // Evening (or once today is over): a look at tomorrow.
            if let t = summary?.tomorrow, isEvening || upcoming.isEmpty {
                Divider()
                HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                    Overline("Tomorrow")
                    Text(tomorrowText(t)).font(.captionText).foregroundStyle(.secondary).lineLimit(2)
                }
            }
        }
    }

    /// What to do: the suggested next task (with why), then today's priorities, each with one reason.
    /// Tick to complete, ▶ to start its timer; everything else is in the To-Do List.
    private var prioritiesCard: some View {
        Card(title: "Today’s priorities", icon: "bolt", fillHeight: true, actionTitle: "To-Do List", action: { openSection(.tasks) }) {
            if let n = summary?.nextAction { nextActionPanel(n) }
            let items = (summary?.priorities ?? []).filter { $0.kind != "overlooked" }
            let overlooked = (summary?.priorities ?? []).filter { $0.kind == "overlooked" }
            if items.isEmpty && overlooked.isEmpty {
                CardEmpty(icon: "checkmark.seal",
                          text: (summary?.taskCounts.open ?? 0) == 0 ? "No open tasks." : "Nothing urgent today. Nice work.")
            } else {
                VStack(spacing: Space.sm) {
                    ForEach(items) { p in
                        TaskRow(task: p.task, onToggle: { complete(p.task) }, reason: p.reason, reasonColor: reasonColor(p))
                        if p.id != items.last?.id { Divider() }
                    }
                }
                if !overlooked.isEmpty {
                    Overline("Might be overlooked").padding(.top, Space.xs)
                    ForEach(overlooked) { p in
                        TaskRow(task: p.task, onToggle: { complete(p.task) }, reason: p.reason, reasonColor: Theme.info)
                            .help("Important or due this week, but not changed for a while")
                    }
                }
            }
        }
    }

    private func nextActionPanel(_ n: NextAction) -> some View {
        let task = summary?.priorities.first { $0.task.id == n.taskId }?.task
        let running = task?.isRunning == true
        return HStack(alignment: .top, spacing: Space.md) {
            Image(systemName: running ? "timer" : "arrow.right.circle")
                .font(.system(size: IconSize.large)).foregroundStyle(Theme.accent)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Overline(running ? "Working on" : "Suggested next")
                Text(n.title).font(.rowTitle).lineLimit(2)
                Text(n.reason).font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: Space.sm)
            if !running {
                Button { act(n.taskId, "start") } label: { Label("Start", systemImage: "play.fill") }
                    .primaryAction()
                    .help("Start this task’s timer")
            }
        }
        .padding(Space.md)
        .tintedPanel(Theme.accent, radius: Radius.md)
    }

    private func reasonColor(_ p: PriorityItem) -> Color {
        switch p.kind {
        case "overdue": Theme.danger
        case "due_today": Theme.warning
        case "in_progress": Theme.accent
        case "high": p.task.priority.tint
        default: Theme.info
        }
    }

    private func act(_ id: Int, _ action: String) {
        Task {
            do {
                let _: TaskItem = try await api!.post("/tasks/\(id)/\(action)", [String: String]())
                events.tasksChanged()
            } catch { self.error = "Couldn’t update that task. Try again in a moment. (\(error.localizedDescription))" }
        }
    }

    // MARK: Charts

    /// 4-week trend vs the 4 weeks before (only when both are known and they differ by 10 points or more).
    private func trend(_ w: HabitWeek) -> (icon: String, color: Color, help: String)? {
        guard let now = w.rate4w, let before = w.ratePrev4w, abs(now - before) >= 0.1 else { return nil }
        let help = "Last 4 weeks \(Int(now * 100))% · the 4 weeks before \(Int(before * 100))%"
        return now > before ? ("arrow.up.right", Theme.success, help) : ("arrow.down.right", Theme.warning, help)
    }

    // MARK: Lists

    /// Habits in one compact card: per habit today's check-off (with value, streak, timer, edit), this week as
    /// seven dots, the week count, recorded timer time and the 4-week trend; a small 5-week heatmap beside it.
    /// Streaks at risk come first. With no goals yet, a one-line "Add a goal" prompt sits at the bottom.
    private var habitsCard: some View {
        Card(title: "Habits", icon: "flame", actionTitle: "Habits", action: { openSection(.habits) }) {
            let today = summary?.habits ?? []
            let weeks = Dictionary((summary?.habitWeeks ?? []).map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
            if today.isEmpty {
                CardEmpty(icon: "flame", text: "No habits yet.")
            } else {
                // (Today's count is in the "Habits today" number at the top of the page.)
                ForEach((summary?.habitWeeks ?? []).filter(\.atRisk)) { w in
                    Label {
                        Text("\(w.name): ").font(.captionText.weight(.semibold)) + Text(w.risk ?? "").font(.captionText)
                    } icon: { Image(systemName: "flame.fill") }
                    .foregroundStyle(Theme.warning)
                }
                let list = VStack(spacing: Space.xs) {
                    ForEach(today) { h in
                        HStack(spacing: Space.md) {
                            HabitCheckRow(habit: h.asHabit, onEdit: { editingHabit = h.asHabit })
                            if let w = weeks[h.id] { weekColumns(w) }
                        }
                    }
                }
                let heat = HabitHeatmap(days: habitDays, cell: 12, showLegend: false)
                    .frame(width: 150)
                    .help("Share of habits done each day, last 5 weeks")
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(heatSummary)
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: Space.lg) {
                        list.frame(minWidth: 640)
                        Divider()
                        heat
                    }
                    list
                }
            }
            if summary?.goals.isEmpty == true {
                Divider()
                HStack(spacing: Space.sm) {
                    Image(systemName: "target").foregroundStyle(.secondary)
                    Text("No goals yet. Goals you add show their progress and pace here.")
                        .font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button { openSection(.goals) } label: { Label("Add a goal", systemImage: "plus") }.tertiaryAction()
                }
            }
        }
    }

    /// What the heatmap shows, in words, for VoiceOver.
    private var heatSummary: String {
        let recent = habitDays.suffix(35).filter { $0.total > 0 }
        guard !recent.isEmpty else { return "Habit history: no data yet" }
        let done = recent.reduce(0) { $0 + $1.completed }, total = recent.reduce(0) { $0 + $1.total }
        return "Habit history, last 5 weeks: \(done) of \(total) habit check-ins done"
    }

    /// This week for one habit: seven dots (done / missed / today / not yet), "1/5", timer time, trend arrow.
    private func weekColumns(_ w: HabitWeek) -> some View {
        HStack(spacing: Space.sm) {
            HStack(spacing: Space.xs) {
                // Each state has its own shape, not only its own colour: ✓ done, × missed, ○ today, dotted ○ not yet.
                ForEach(Array(w.weekDays.enumerated()), id: \.offset) { _, m in
                    Image(systemName: m == "done" ? "checkmark.circle.fill" : m == "missed" ? "xmark.circle"
                                      : m == "today" ? "circle" : "circle.dotted")
                        .font(.system(size: IconSize.small))
                        .foregroundStyle(m == "done" ? Theme.success : m == "today" ? Theme.textSecondary : Theme.textMuted)
                }
            }
            .help(w.frequency == "daily" ? "This week: \(w.weekDone) of \(w.weekTarget) days so far" : "This week: \(w.weekDone) of \(w.weekTarget)")
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("This week: \(w.weekDone) of \(w.weekTarget)")
            Text("\(w.weekDone)/\(w.weekTarget)").font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 30, alignment: .trailing)
            Text(w.weekSeconds > 0 ? hours(w.weekSeconds / 60) : "").font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 44, alignment: .trailing)
                .help(w.weekSeconds > 0 ? "Recorded with the timer this week (\(w.weekSessions) \(w.weekSessions == 1 ? "session" : "sessions"))" : "")
            Group {
                if let t = trend(w) { Image(systemName: t.icon).font(.smallText.weight(.bold)).foregroundStyle(t.color).help(t.help) }
            }
            .frame(width: 12)
        }
    }

    /// Open goals with progress and pace (shown once there is at least one goal).
    private var goalsCard: some View {
        Card(title: "Goals", icon: "target", fillHeight: true, actionTitle: "Goals", action: { openSection(.goals) }) {
            VStack(alignment: .leading, spacing: Space.md) {
                let goals = summary?.goals ?? []
                ForEach(goals.prefix(4)) { g in
                    VStack(alignment: .leading, spacing: Space.xs) {
                        HStack {
                            Text(g.title).lineLimit(2).help(g.title)
                            Spacer()
                            if g.behind { StatusBadge(text: "Behind pace", color: Theme.warning) }
                            Text("\(g.percent)%").font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        ProgressBar(value: Double(g.percent) / 100, tint: EventColor.indigo)
                        if let left = g.daysLeft {
                            Text(left < 0 ? LocalizedStringKey("Target date passed") : left == 0 ? "Due today" : "^[\(left) day](inflect: true) left")
                                .font(.smallText).foregroundStyle(left < 0 ? Theme.danger : Theme.textMuted)
                        }
                    }
                }
                if goals.count > 4 {
                    Text("\(goals.count - 4) more in Goals").font(.captionText).foregroundStyle(.secondary)
                }
            }
        }
    }


    // MARK: System

    /// The local AI and the Telegram bot, one click away (they used to be two full cards). Each opens its controls.
    private var statusStrip: some View {
        HStack(spacing: Space.sm) {
            StatusChip(icon: "sparkles", text: aiText, tint: aiTint) { showingAI = true }
                .help("Local AI (Ollama): choose, start or stop the model")
                .popover(isPresented: $showingAI, arrowEdge: .top) { AIAssistantCard().frame(width: 400) }
            StatusChip(icon: "paperplane", text: telegramText, tint: telegramTint) { showingTelegram = true }
                .help("Telegram bot: connect or disconnect")
                .popover(isPresented: $showingTelegram, arrowEdge: .top) { telegramCard.frame(width: 340) }
            Spacer(minLength: Space.sm)
            if let t = summary?.generatedAt {
                Text("Updated \(AppTime.time(t))").font(.captionText).foregroundStyle(Theme.textMuted)
            }
        }
    }

    private var aiRunning: Bool {
        guard let a = aiStatus, a.reachable else { return false }
        return (a.loaded ?? []).contains(a.model)
    }

    private var aiText: String {
        guard let a = aiStatus else { return "Local AI" }
        if !a.reachable { return a.idle == true ? "Local AI idle" : "Local AI off" }
        return "\(a.model) · " + (aiRunning ? "running" : a.modelAvailable ? "ready" : "not installed")
    }

    private var aiTint: Color {
        guard let a = aiStatus else { return Theme.textMuted }
        return !a.reachable ? Theme.textMuted : aiRunning ? Theme.success : a.modelAvailable ? Theme.info : Theme.warning
    }

    private var telegramText: String {
        guard let t = telegram else { return "Telegram" }
        return !t.configured ? "Telegram not set up" : t.running ? (t.paused ? "Telegram paused" : "Telegram connected") : "Telegram disconnected"
    }

    private var telegramTint: Color {
        guard let t = telegram, t.configured else { return Theme.textMuted }
        return t.error != nil ? Theme.warning : t.running ? Theme.success : Theme.textMuted
    }

    /// The Telegram bot in its own box: disconnecting it leaves the assistant in the app untouched.
    private var telegramCard: some View {
        Card(title: "Telegram bot", icon: "paperplane", fillHeight: true, plain: true) {
            if let t = telegram {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: t.configured && t.running && t.error == nil)
                    Text(!t.configured ? "Not set up" : t.running ? (t.paused ? "Paused" : "Connected") : "Disconnected").font(.rowTitle)
                }
                Text(!t.configured ? "Add your bot token in Settings → Telegram."
                     : t.running ? "@\(t.botUsername ?? "bot")" + (t.paused ? " · paused: only you get answers" : " answers in Telegram")
                     : "Nobody gets answers in Telegram. The assistant here still works.")
                    .font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if let e = t.error, t.configured {
                    Label(e, systemImage: "exclamationmark.triangle").font(.captionText).foregroundStyle(Theme.textPrimary)
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                }
                Spacer(minLength: 0)
                HStack(spacing: Space.sm) {
                    if !t.configured {
                        Button("Set Up Telegram") {
                            UserDefaults.standard.set("Telegram", forKey: "settingsPage")
                            openSection(.settings)
                        }
                    } else if t.running {
                        Button(telegramBusy ? "Disconnecting…" : "Disconnect", role: .destructive) {
                            Task { await setTelegram(false) }
                        }
                        .disabled(telegramBusy)
                        .help("Stop the Telegram bot. Your token stays saved; the assistant in this app keeps working.")
                    } else {
                        Button(telegramBusy ? "Connecting…" : "Connect") { Task { await setTelegram(true) } }
                            .primaryAction()
                            .disabled(telegramBusy)
                    }
                    Button("Users") { openSection(.users) }
                }
            } else {
                LoadingState(text: "Checking…")
            }
        }
    }

    private func setTelegram(_ on: Bool) async {
        struct Body: Encodable { let enabled: Bool }
        telegramBusy = true
        defer { telegramBusy = false }
        do { telegram = try await api?.put("/telegram/enabled", Body(enabled: on)) }
        catch {
            self.error = "Couldn’t \(on ? "connect" : "disconnect") the Telegram bot. Check the bot token in Settings → Telegram, then try again. (\(error.localizedDescription))"
        }
    }

    // MARK: Helpers

    /// Free time still ahead today (the backend's free blocks include hours that have already passed).
    private var freeLeft: Int {
        (summary?.freeSlots ?? []).reduce(0) { sum, f in
            guard let a = f.start, let b = f.end else { return sum }
            return sum + max(0, Int(b.timeIntervalSince(max(a, .now)) / 60))
        }
    }

    /// Under the bar: today's 24 hours in two numbers (the events themselves are named in the list).
    private func timeLegend(_ t: TimeBreakdown) -> some View {
        Text("\(hours(t.busyMinutes)) scheduled · \(hours(t.freeMinutes)) free today")
            .font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
            .help("All of today’s calendar, including what’s already past. Hover the bar to see each block.")
    }

    /// One event in the Today list: colour bar, title, time and length; "Now" or the countdown on the right.
    private func eventRow(_ item: ScheduleItem, next: Bool) -> some View {
        let past = item.endAt <= .now  // ended: quieter text (still readable), and a checkmark at the end
        let meta = "\(AppTime.time(item.startAt)) – \(AppTime.time(item.endAt))"
            + " · \(hours(max(0, Int(item.endAt.timeIntervalSince(item.startAt) / 60))))"
            + (item.location.map { " · \($0)" } ?? "")
        return HStack(spacing: Space.md) {
            RoundedRectangle(cornerRadius: Radius.xs, style: .continuous).fill(itemColor(item)).frame(width: 4, height: 30)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(item.title).lineLimit(2)
                    .foregroundStyle(past ? Theme.textSecondary : Theme.textPrimary)
                Text(meta).font(.captionText).foregroundStyle(past ? Theme.textMuted : Theme.textSecondary).lineLimit(1)
            }
            .help("\(item.title), \(meta)")
            Spacer()
            if !item.conflictsWith.isEmpty && item.endAt > .now {
                Image(systemName: "exclamationmark.triangle").foregroundStyle(Theme.warning)
                    .help("Overlaps another item")
            }
            if item.endAt <= .now {
                Image(systemName: "checkmark").font(.captionText).foregroundStyle(.secondary).help("Done")
            } else if item.startAt <= .now {
                Text("Now").font(.captionText.weight(.semibold)).foregroundStyle(Theme.accent)
            } else if next {
                Text(countdown(item.startAt)).font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
            }
        }
    }

    /// "in 42 min" / "in 1h 8m" / "at 9:00 PM" for the next event's row.
    private func countdown(_ at: Date) -> String {
        let mins = Int(at.timeIntervalSince(.now) / 60)
        return mins < 1 ? "starting" : mins < 180 ? "in \(hours(mins))" : "at \(AppTime.time(at))"
    }

    private func tomorrowText(_ t: TomorrowPreview) -> String {
        var parts: [String] = []
        if t.events == 0 {
            parts.append("nothing scheduled")
        } else {
            var first = "\(t.events) event\(t.events == 1 ? "" : "s")"
            if let at = t.firstEventAt { first += ", from \(AppTime.time(at))" }
            parts.append(first)
        }
        if t.tasksDue > 0 { parts.append("\(t.tasksDue) task\(t.tasksDue == 1 ? "" : "s") due") }
        let text = parts.joined(separator: " · ")
        return text.prefix(1).uppercased() + text.dropFirst()
    }

    private var isEvening: Bool { AppTime.calendar.component(.hour, from: .now) >= 17 }

    private func itemColor(_ item: ScheduleItem) -> Color {
        EventColor.of(item)
    }

    private func trend(_ now: Int, _ before: Int) -> String? {
        guard before > 0 || now > 0 else { return nil }
        return now == before ? "same as last week" : now > before ? "↑ from \(before) last week" : "↓ from \(before) last week"
    }

    private func hours(_ minutes: Int) -> String {
        if minutes < 60 { return "\(minutes)m" }
        let h = minutes / 60, m = minutes % 60
        return m == 0 ? "\(h)h" : "\(h)h \(m)m"
    }

    // MARK: Data

    private var isLate: Bool { !(5..<22).contains(AppTime.calendar.component(.hour, from: .now)) }

    private var greeting: String {
        switch AppTime.calendar.component(.hour, from: .now) {
        case 5..<12: "Good morning"
        case 12..<17: "Good afternoon"
        case 17..<22: "Good evening"
        default: "Hello"
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            async let s: DashboardData = api.get("/dashboard")
            async let st: AllSettings = api.get("/settings")
            summary = try await s
            let settings = try? await st
            userName = settings?.general.userName
            error = nil
            // Extra charts: each is optional, so one failing never blanks the dashboard.
            async let t: [TaskItem] = api.get("/tasks")
            async let hc: [DayCompletion] = api.get("/habits/completion", query: ["days": "42"])
            openTasks = ((try? await t) ?? []).filter { $0.status != .completed && $0.courseId == nil }  // no academics
            habitDays = (try? await hc) ?? []
            aiStatus = (try? await api.get("/ai/status")) ?? aiStatus  // keep the AI chip live (idle ↔ running)
        } catch is CancellationError {
        } catch {
            self.error = summary == nil
                ? "proto_1’s backend didn’t answer (\(error.localizedDescription))."
                : "Couldn’t refresh the Dashboard; showing what loaded earlier. (\(error.localizedDescription))"
        }
    }


    private func complete(_ task: TaskItem) {
        Task {
            do {
                let _: TaskItem = try await api!.post("/tasks/\(task.id)/complete", [String: String]())
                events.tasksChanged()
            } catch { self.error = "Couldn’t mark “\(task.title)” done. Try again in a moment. (\(error.localizedDescription))" }
        }
    }
}

/// ⌘N from anywhere: add a task, note, habit or event without leaving the current screen.
struct QuickAddSheet: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Environment(\.dismiss) private var dismiss
    var openNote: (Int) -> Void
    @State private var kind = "Task"
    @State private var noteTitle = ""
    @State private var error: String?

    var body: some View {
        VStack(spacing: 0) {
            Picker("Add", selection: $kind) {
                ForEach(["Task", "Event", "Note", "Habit"], id: \.self) { Text($0) }
            }
            .pickerStyle(.segmented).labelsHidden().padding([.horizontal, .top])
            Group {
                switch kind {
                case "Task": TaskEditor(task: nil) { events.tasksChanged() }
                case "Event": NewEventSheet(start: nil) { events.dataChanged() }
                case "Habit": HabitEditor(habit: nil) { events.dataChanged() }
                default: noteForm
                }
            }
            .environment(\.editorTitleHidden, true)
        }
    }

    private var noteForm: some View {
        Form {
            TextField("Title", text: $noteTitle, prompt: Text("e.g. Lecture 4: Bonds"))
            Text("Creates the note and opens it in Notes so you can write.").font(.captionText).foregroundStyle(.secondary)
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Create") {
                    Task {
                        do {
                            let title = noteTitle.trimmingCharacters(in: .whitespaces)
                            let n: Note = try await api!.post("/notes", NoteInput(title: title.isEmpty ? "Untitled" : title, content: ""))
                            events.dataChanged()
                            dismiss()
                            openNote(n.id)
                        } catch { self.error = "Couldn’t create the note. Try again in a moment. (\(error.localizedDescription))" }
                    }
                }
            }
        }
    }
}
