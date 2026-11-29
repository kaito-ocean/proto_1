import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSection: (SidebarItem) -> Void

    @State private var summary: TodaySummary?
    @State private var week: WeekReport?
    @State private var openTasks: [TaskItem] = []
    @State private var habitDays: [DayCompletion] = []
    @State private var goals: [Goal] = []
    @State private var userName: String?
    @State private var aiStatus: AIStatus?
    @State private var ollamaURL: String?
    @State private var ollamaAction: String?  // "start" | "kill" while working
    @State private var aiError: String?
    @State private var telegram: TelegramStatus?
    @State private var telegramBusy = false
    @State private var error: String?
    @State private var checkingAI = false
    @State private var editingHabit: Habit?
    @State private var newTask = false
    @State private var timeBreakdown: TimeBreakdown?
    @AppStorage("dashboardTimePeriod") private var timePeriod = "today"
    @State private var aiHelp = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                header
                if let error { ErrorBanner(message: error) { self.error = nil } }
                stats
                WeatherCard(openSettings: {
                    UserDefaults.standard.set("Weather", forKey: "settingsPage")
                    openSection(.settings)
                })
                row { todayCard.frame(maxWidth: .infinity).layoutPriority(2); focusCard.frame(width: 360) }
                row { busyCard; tasksDoneCard; tasksDonutCard }
                row { habitsCard; habitHeatmapCard; goalsCard }
                timeCard
                row { deadlinesCard; aiCard; telegramCard }
            }
            .padding(28)
            .frame(maxWidth: 1240, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .navigationTitle("Dashboard")
        .sheet(item: $editingHabit) { HabitEditor(habit: $0) { events.dataChanged() } }
        .sheet(isPresented: $newTask) { TaskEditor(task: nil) { events.tasksChanged() } }
        .task(id: events.dataVersion) { await load() }
        .task { await checkAI() }
    }

    /// Cards side by side, all as tall as the tallest one.
    private func row<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        HStack(alignment: .top, spacing: 16) { content() }
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: Header & numbers

    private var header: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 4) {
                Text(greeting + (userName.map { ", \($0)" } ?? (isLate ? ", night owl" : "")))
                    .font(.largeTitle.weight(.semibold))
                Text(AppTime.longDate(.now)).foregroundStyle(.secondary)
            }
            Spacer()
            HStack(spacing: 8) {
                Button { newTask = true } label: { Label("New task", systemImage: "plus") }
                Button { openSection(.schedule) } label: { Label("Calendar", systemImage: "calendar") }
                Button { openSection(.assistant) } label: { Label("Ask AI", systemImage: "sparkles") }
                    .buttonStyle(.borderedProminent)
            }
            .controlSize(.large)
        }
    }

    private var stats: some View {
        let c = summary?.taskCounts
        let habits = summary?.habits ?? []
        let done = habits.filter(\.stats.doneToday).count
        let freeMin = freeLeft
        let overdue = c?.overdue ?? 0
        return HStack(spacing: 12) {
            StatTile(value: "\(c?.open ?? 0)", label: "Open tasks", icon: "tray.full", color: .blue)
            StatTile(value: "\(c?.dueToday ?? 0)", label: "Due today", icon: "calendar.badge.clock", color: .purple)
            StatTile(value: "\(overdue)", label: "Overdue", icon: "exclamationmark.triangle",
                     color: overdue == 0 ? .secondary : .orange)
            StatTile(value: habits.isEmpty ? "–" : "\(done)/\(habits.count)", label: "Habits today", icon: "flame",
                     color: .green, progress: habits.isEmpty ? nil : Double(done) / Double(habits.count))
            StatTile(value: hours(freeMin), label: "Free today", icon: "clock", color: .mint)
            StatTile(value: "\(c?.completedThisWeek ?? 0)", label: "Done this week", icon: "checkmark.circle", color: .teal,
                     note: week.flatMap { trend($0.tasksCompleted, $0.previousWeekTasksCompleted) })
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: Today

    private var todayCard: some View {
        Card(title: "Today", icon: "calendar", fillHeight: true, actionTitle: "Calendar", action: { openSection(.schedule) }) {
            let items = summary?.schedule ?? []
            DayTimeline(items: items, free: summary?.freeSlots ?? [], day: .now)
            let upcoming = items.filter { $0.endAt > .now && $0.allDay != true }
            let earlier = items.count - upcoming.count
            if items.isEmpty {
                CardEmpty(icon: "sun.max", text: "Nothing scheduled today.")
            } else if upcoming.isEmpty {
                CardEmpty(icon: "moon.stars", text: "That's everything for today.")
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(upcoming.prefix(4)) { item in
                        HStack(spacing: 10) {
                            RoundedRectangle(cornerRadius: 2).fill(itemColor(item)).frame(width: 4, height: 30)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.title).lineLimit(1)
                                Text("\(AppTime.time(item.startAt)) – \(AppTime.time(item.endAt))"
                                     + (item.location.map { " · \($0)" } ?? ""))
                                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            Spacer()
                            if item.startAt <= .now {
                                Text("Now").font(.caption.weight(.semibold)).foregroundStyle(.red)
                            } else if !item.conflictsWith.isEmpty {
                                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                                    .help("Overlaps another item")
                            }
                        }
                    }
                }
            }
            HStack {
                if earlier > 0 { Text("\(earlier) earlier today").font(.caption).foregroundStyle(.secondary) }
                if upcoming.count > 4 { Text("· \(upcoming.count - 4) more").font(.caption).foregroundStyle(.secondary) }
                Spacer()
                if freeLeft > 0 {
                    Label("\(hours(freeLeft)) free left", systemImage: "circle.fill").font(.caption).foregroundStyle(.green)
                        .labelStyle(.titleAndIcon)
                }
            }
        }
    }

    private var focusCard: some View {
        Card(title: "Needs attention", icon: "bolt", fillHeight: true, actionTitle: "Tasks", action: { openSection(.tasks) }) {
            let items = summary?.attention ?? []
            if items.isEmpty {
                CardEmpty(icon: "checkmark.seal",
                          text: (summary?.taskCounts.open ?? 0) == 0 ? "No open tasks." : "Nothing urgent. Nice work.")
            } else {
                VStack(spacing: 6) {
                    ForEach(items.prefix(5)) { task in
                        TaskRow(task: task) { complete(task) }
                        if task.id != items.prefix(5).last?.id { Divider() }
                    }
                }
            }
        }
    }

    // MARK: Charts

    private var busyCard: some View {
        Card(title: "Busy hours", icon: "chart.bar.fill", fillHeight: true) {
            if let w = week {
                let total = w.days.reduce(0) { $0 + $1.scheduledMinutes }
                Text("\(hours(total)) scheduled this week").font(.caption).foregroundStyle(.secondary)
                WeekBusyChart(days: w.days).frame(height: 130)
            } else { ProgressView() }
        }
    }

    private var tasksDoneCard: some View {
        Card(title: "Tasks done", icon: "checkmark.circle", fillHeight: true) {
            if let w = week {
                Text("\(w.tasksCompleted) done · \(w.tasksCreated) added this week").font(.caption).foregroundStyle(.secondary)
                WeekTasksChart(days: w.days).frame(height: 130)
            } else { ProgressView() }
        }
    }

    private var tasksDonutCard: some View {
        Card(title: "Open tasks", icon: "tray.full", fillHeight: true, actionTitle: "All", action: { openSection(.tasks) }) {
            if openTasks.isEmpty {
                CardEmpty(icon: "tray", text: "No open tasks.")
            } else {
                let order: [(Priority, String, Color)] = [(.urgent, "Urgent", .red), (.high, "High", .orange),
                                                          (.medium, "Medium", .blue), (.low, "Low", .gray)]
                let slices = order.compactMap { p, name, color -> DonutChart.Slice? in
                    let n = openTasks.filter { $0.priority == p }.count
                    return n == 0 ? nil : DonutChart.Slice(label: name, value: Double(n), color: color)
                }
                DonutChart(slices: slices, center: "\(openTasks.count)", centerLabel: "open")
                let withDate = openTasks.filter { $0.dueAt != nil }.count
                Text("\(withDate) with a due date · \(openTasks.count - withDate) without")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private var habitHeatmapCard: some View {
        Card(title: "Habit streaks", icon: "square.grid.3x3.fill", fillHeight: true, actionTitle: "Habits", action: { openSection(.habits) }) {
            if habitDays.allSatisfy({ $0.total == 0 }) {
                CardEmpty(icon: "flame", text: "Check off habits to fill this in.")
            } else {
                let active = habitDays.filter { $0.total > 0 }
                let rate = active.isEmpty ? 0 : Double(active.reduce(0) { $0 + $1.completed }) / Double(active.reduce(0) { $0 + $1.total })
                Text("\(Int(rate * 100))% of habits done over the last 5 weeks").font(.caption).foregroundStyle(.secondary)
                HabitHeatmap(days: habitDays)
            }
        }
    }

    /// Where the time goes, by activity (e.g. Sleep, classes), other events and free time — today or this week.
    private var timeCard: some View {
        Card(title: "Where your time goes", icon: "chart.pie") {
            HStack {
                Picker("", selection: $timePeriod) {
                    Text("Today").tag("today")
                    Text("This week").tag("week")
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 220)
                Spacer()
                if let t = timeBreakdown {
                    Text("\(hours(t.busyMinutes)) scheduled · \(hours(t.freeMinutes)) free of \(hours(t.totalMinutes))")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let t = timeBreakdown {
                let shown = t.slices.filter { $0.minutes > 0 }
                let colors = sliceColors(shown)
                HStack(alignment: .top, spacing: 28) {
                    DonutChart(slices: shown.map { .init(label: $0.label, value: Double($0.minutes), color: colors[$0.label] ?? .gray) },
                               center: hours(t.freeMinutes), centerLabel: "free", format: { hours(Int($0)) },
                               showLegend: false)
                        .frame(width: 140)
                    // Share of the period per activity.
                    VStack(alignment: .leading, spacing: 7) {
                        ForEach(shown, id: \.label) { sl in
                            let share = Double(sl.minutes) / Double(max(1, t.totalMinutes))
                            HStack(spacing: 8) {
                                Circle().fill(colors[sl.label] ?? .gray).frame(width: 8, height: 8)
                                Text(sl.label).font(.callout).lineLimit(1).frame(width: 190, alignment: .leading)
                                GeometryReader { g in
                                    ZStack(alignment: .leading) {
                                        Capsule().fill(Color.secondary.opacity(0.12))
                                        Capsule().fill(colors[sl.label] ?? .gray).frame(width: max(3, g.size.width * share))
                                    }
                                }
                                .frame(height: 6)
                                Text(hours(sl.minutes)).font(.callout.monospacedDigit()).frame(width: 62, alignment: .trailing)
                                Text("\(Int((share * 100).rounded()))%").font(.caption.monospacedDigit())
                                    .foregroundStyle(.secondary).frame(width: 34, alignment: .trailing)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity)
                    if t.period == "week", let days = t.byDay, !days.isEmpty {
                        Chart(days, id: \.self) { d in
                            BarMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                                    y: .value("Hours", Double(d.minutes) / 60))
                                .foregroundStyle(colors[d.label] ?? .gray)
                                .cornerRadius(2)
                        }
                        .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.narrow))) } }
                        .chartYAxis { AxisMarks(position: .leading, values: [0, 6, 12, 18, 24]) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)h") } }
                        .chartYScale(domain: 0...24)
                        .frame(width: 300, height: 170)
                    }
                }
                Text(t.period == "week" ? "Bars: scheduled hours each day by activity; the rest of each day is free. All-day and “free” events aren't counted."
                                        : "Share of today (24 h) by activity. All-day and “free” events aren't counted.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .task(id: "\(timePeriod)|\(events.dataVersion)") {
            timeBreakdown = try? await api?.get("/analytics/time", query: ["period": timePeriod])
        }
    }

    /// One colour per activity, the same in the ring, the list and the week chart.
    private func sliceColors(_ slices: [TimeSlice]) -> [String: Color] {
        var out: [String: Color] = [:]
        for sl in slices {
            switch sl.kind {
            case "free": out[sl.label] = .green.opacity(0.75)
            case "other": out[sl.label] = .gray
            case "class": out[sl.label] = .cyan
            default: out[sl.label] = EventColor.forTitle(sl.label)  // same colour as in the calendar
            }
        }
        return out
    }

    // MARK: Lists

    private var habitsCard: some View {
        Card(title: "Habits today", icon: "flame", fillHeight: true) {
            let today = summary?.habits ?? []
            if today.isEmpty {
                CardEmpty(icon: "flame", text: "No habits yet.")
            } else {
                let done = today.filter(\.stats.doneToday).count
                ProgressView(value: Double(done), total: Double(today.count)) {
                    Text("\(done) of \(today.count) done").font(.caption).foregroundStyle(.secondary)
                }
                .tint(.green)
                VStack(spacing: 6) {
                    ForEach(today) { h in
                        HabitCheckRow(habit: h.asHabit, onEdit: { editingHabit = h.asHabit })
                    }
                }
            }
        }
    }

    private var goalsCard: some View {
        Card(title: "Goals", icon: "target", fillHeight: true, actionTitle: "Goals", action: { openSection(.goals) }) {
            let active = goals.filter { !$0.completed }
            if active.isEmpty {
                CardEmpty(icon: "target", text: goals.isEmpty ? "No goals yet." : "All goals reached!")
            } else {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(active.prefix(4)) { g in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(g.title).lineLimit(1)
                                Spacer()
                                Text("\(Int(g.progress))%").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                            }
                            ProgressView(value: min(100, max(0, g.progress)), total: 100).tint(.indigo)
                            if let d = g.targetDate.flatMap(DayString.date) {
                                Text("by \(AppTime.style(.dateTime.month(.abbreviated).day()).format(d))")
                                    .font(.caption2).foregroundStyle(.tertiary)
                            }
                        }
                    }
                }
            }
        }
    }

    private var deadlinesCard: some View {
        Card(title: "Upcoming deadlines", icon: "graduationcap", fillHeight: true, actionTitle: "Academics", action: { openSection(.school) }) {
            let items = summary?.assignments ?? []
            if items.isEmpty {
                CardEmpty(icon: "checkmark.circle", text: "Nothing due in the next two weeks.")
            } else {
                VStack(spacing: 4) { ForEach(items.prefix(5)) { AssignmentRow(assignment: $0, showCourse: true) } }
            }
        }
    }

    // MARK: System

    private var aiCard: some View {
        Card(title: "AI assistant", icon: "sparkles", fillHeight: true) {
            if let s = aiStatus {
                HStack(spacing: 8) {
                    StatusDot(ok: s.reachable && s.modelAvailable)
                    Text(s.reachable ? (s.modelAvailable ? "Running" : "Model missing") : "Not running").font(.headline)
                }
                Text(s.reachable ? s.model + (s.modelAvailable ? "" : " isn't installed in Ollama")
                                 : "Start Ollama to chat with the assistant.")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                if let err = s.error, s.reachable { Text(err).font(.caption).foregroundStyle(.secondary) }
                if s.reachable { ModelSwitcher().padding(.top, 2) }
            } else {
                HStack { ProgressView().controlSize(.small); Text("Checking Ollama…").foregroundStyle(.secondary) }
            }
            if let aiError { ErrorBanner(message: aiError) { self.aiError = nil } }
            Spacer(minLength: 0)
            HStack(spacing: 8) {
                powerButton
                Button(checkingAI ? "Checking…" : "Recheck") { Task { await checkAI() } }
                    .disabled(checkingAI || ollamaAction != nil)
                Spacer()
                Button { aiHelp.toggle() } label: { Image(systemName: "questionmark.circle") }
                    .buttonStyle(.borderless).help("How to start the AI manually")
                    .popover(isPresented: $aiHelp, arrowEdge: .bottom) { aiHelpText }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .aiModelChanged)) { _ in Task { await checkAI() } }
    }

    private var aiHelpText: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("How to start the AI manually").font(.headline)
            Text("sudoAI's AI runs in **Ollama**, a separate app on your Mac.")
            Text("**1.** Open **Ollama** from Applications (or Spotlight: ⌘ Space, type “Ollama”). A llama icon appears in the menu bar.")
            Text("**2.** Or in Terminal run `ollama serve` and leave that window open.")
            Text("**3.** Back here, click **Recheck**. The first answer can take a little longer while the model loads.")
            Text("**Model missing?** In Terminal: `ollama list` shows installed models; choose one in Settings → AI, or download yours with `ollama pull \(aiStatus?.model ?? "qwen3.5:9b")` (large download).")
            Text("**Not installed?** Download it from ollama.com/download.")
        }
        .font(.callout)
        .textSelection(.enabled)
        .padding(16)
        .frame(width: 380, alignment: .leading)
    }

    /// The Telegram bot in its own box: disconnecting it leaves the assistant in the app untouched.
    private var telegramCard: some View {
        Card(title: "Telegram bot", icon: "paperplane", fillHeight: true) {
            if let t = telegram {
                HStack(spacing: 8) {
                    StatusDot(ok: t.configured && t.running && t.error == nil)
                    Text(!t.configured ? "Not set up" : t.running ? "Connected" : "Disconnected").font(.headline)
                }
                Text(!t.configured ? "Add your bot token in Settings → Telegram."
                     : t.running ? "@\(t.botUsername ?? "bot")" + (t.paused ? " · paused: only you get answers" : " answers in Telegram")
                     : "Nobody gets answers in Telegram. The assistant here still works.")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                if let e = t.error, t.configured { Text(e).font(.caption).foregroundStyle(.orange).lineLimit(2) }
                Spacer(minLength: 0)
                HStack(spacing: 8) {
                    if !t.configured {
                        Button("Set up") { openSection(.settings) }
                    } else if t.running {
                        Button(telegramBusy ? "Disconnecting…" : "Disconnect", role: .destructive) {
                            Task { await setTelegram(false) }
                        }
                        .disabled(telegramBusy)
                        .help("Stop the Telegram bot. Your token stays saved; the assistant in this app keeps working.")
                    } else {
                        Button(telegramBusy ? "Connecting…" : "Connect") { Task { await setTelegram(true) } }
                            .buttonStyle(.borderedProminent)
                            .disabled(telegramBusy)
                    }
                    Button("Users") { openSection(.users) }
                }
            } else {
                HStack { ProgressView().controlSize(.small); Text("Checking…").foregroundStyle(.secondary) }
            }
        }
    }

    private func setTelegram(_ on: Bool) async {
        struct Body: Encodable { let enabled: Bool }
        telegramBusy = true
        defer { telegramBusy = false }
        do { telegram = try await api?.put("/telegram/enabled", Body(enabled: on)) }
        catch { self.error = error.localizedDescription }
    }

    // MARK: Helpers

    /// Free time still ahead today (the backend's free blocks include hours that have already passed).
    private var freeLeft: Int {
        (summary?.freeSlots ?? []).reduce(0) { sum, f in
            guard let a = f.start, let b = f.end else { return sum }
            return sum + max(0, Int(b.timeIntervalSince(max(a, .now)) / 60))
        }
    }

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

    @ViewBuilder private var powerButton: some View {
        let running = aiStatus?.reachable == true
        if !OllamaControl.isLocal(ollamaURL) {
            Button("Start") {}.disabled(true)
                .help("Ollama is set to another computer (\(ollamaURL ?? "")); start or stop it there.")
        } else if let action = ollamaAction {
            Button(action == "start" ? "Starting…" : "Stopping…") {}.disabled(true)
        } else if running {
            Button("Kill", role: .destructive) { Task { await setOllama(running: false) } }
                .help("Stop Ollama (frees the memory the model uses). Any reply being written stops.")
        } else {
            Button("Start") { Task { await setOllama(running: true) } }
                .buttonStyle(.borderedProminent)
                .help("Open Ollama in the background")
        }
    }

    /// Start or stop Ollama, then wait until its status actually changes (up to 30 s).
    private func setOllama(running: Bool) async {
        ollamaAction = running ? "start" : "kill"
        aiError = nil
        defer { ollamaAction = nil }
        do {
            if running { try await OllamaControl.start() } else { await OllamaControl.stop() }
        } catch {
            aiError = error.localizedDescription
            return
        }
        for _ in 0..<30 {
            try? await Task.sleep(for: .seconds(1))
            aiStatus = try? await api?.get("/ai/status")
            if (aiStatus?.reachable == true) == running { return }
        }
        aiError = running ? "Ollama didn't respond within 30 seconds. Try opening it from Applications (see the steps below)."
                          : "Ollama is still running. Quit it from its menu-bar icon."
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
            async let s: TodaySummary = api.get("/dashboard/today")
            async let w: WeekReport = api.get("/analytics/week")
            async let st: AllSettings = api.get("/settings")
            (summary, week) = try await (s, w)
            let settings = try? await st
            userName = settings?.general.userName
            ollamaURL = settings?.ai.ollamaUrl
            error = nil
            // Extra charts: each is optional, so one failing never blanks the dashboard.
            async let t: [TaskItem] = api.get("/tasks")
            async let hc: [DayCompletion] = api.get("/habits/completion", query: ["days": "42"])
            async let g: [Goal] = api.get("/goals")
            openTasks = ((try? await t) ?? []).filter { $0.status != .completed }
            habitDays = (try? await hc) ?? []
            goals = (try? await g) ?? []
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func checkAI() async {
        telegram = try? await api?.get("/telegram/status")
        checkingAI = true
        defer { checkingAI = false }
        aiStatus = try? await api?.get("/ai/status")
    }

    private func complete(_ task: TaskItem) {
        Task {
            do {
                let _: TaskItem = try await api!.post("/tasks/\(task.id)/complete", [String: String]())
                events.tasksChanged()
            } catch { self.error = error.localizedDescription }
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
            Picker("", selection: $kind) {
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
            Text("Creates the note and opens it in Notes so you can write.").font(.caption).foregroundStyle(.secondary)
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 460)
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
                        } catch { self.error = error.localizedDescription }
                    }
                }
            }
        }
    }
}
