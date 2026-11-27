import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSection: (SidebarItem) -> Void

    @State private var summary: TodaySummary?
    @State private var week: WeekReport?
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

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                header
                if let error { ErrorBanner(message: error) { self.error = nil } }
                overview
                HStack(alignment: .top, spacing: 16) {
                    VStack(spacing: 16) {
                        scheduleCard
                        attentionCard
                    }
                    VStack(spacing: 16) {
                        habitsCard
                        assignmentsCard
                        aiCard
                        telegramCard
                    }
                }
                weekCard
            }
            .padding(28)
            .frame(maxWidth: 1180, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .navigationTitle("Dashboard")
        .sheet(item: $editingHabit) { HabitEditor(habit: $0) { events.dataChanged() } }
        .task(id: events.dataVersion) { await load() }
        .task { await checkAI() }
    }

    // MARK: Sections

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(greeting + (userName.map { ", \($0)" } ?? (isLate ? ", night owl" : ""))).font(.largeTitle.weight(.semibold))
            Text(AppTime.longDate(.now)).foregroundStyle(.secondary)
        }
    }

    private var overview: some View {
        let c = summary?.taskCounts
        let habits = summary?.habits ?? []
        let habitsDone = habits.filter(\.stats.doneToday).count
        return HStack(spacing: 12) {
            stat("Open tasks", "\(c?.open ?? 0)", "tray.full", .blue)
            stat("Due today", "\(c?.dueToday ?? 0)", "calendar", .purple)
            stat("Overdue", "\(c?.overdue ?? 0)", "exclamationmark.circle", (c?.overdue ?? 0) == 0 ? .secondary : .orange)
            stat("Habits today", habits.isEmpty ? "–" : "\(habitsDone)/\(habits.count)", "flame", .green)
            stat("Done this week", "\(c?.completedThisWeek ?? 0)", "checkmark.circle", .teal)
        }
        .fixedSize(horizontal: false, vertical: true)  // every card as tall as the tallest
    }

    private func stat(_ label: String, _ value: String, _ icon: String, _ color: Color) -> some View {
        Card(fillHeight: true) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text(value).font(.title.weight(.semibold)).monospacedDigit()
                    Text(label).font(.callout).foregroundStyle(.secondary).lineLimit(2)
                }
                Spacer()
                Image(systemName: icon).font(.title2).foregroundStyle(color)
            }
            .frame(maxHeight: .infinity, alignment: .top)
        }
    }

    private var scheduleCard: some View {
        Card(title: "Today's schedule", icon: "calendar") {
            let items = summary?.schedule ?? []
            if items.isEmpty {
                Text("Nothing scheduled today.").foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(items) { item in
                        HStack(alignment: .top, spacing: 10) {
                            Text(AppTime.time(item.startAt))
                                .font(.callout.monospacedDigit()).foregroundStyle(.secondary).frame(width: 72, alignment: .leading)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.title).strikethrough(item.completed)
                                    .foregroundStyle(item.endAt < .now ? .secondary : .primary)
                                Text([item.isClass ? "Class" : item.category?.capitalized, item.location,
                                      "until \(AppTime.time(item.endAt))"]
                                    .compactMap { $0 }.joined(separator: " · "))
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if !item.conflictsWith.isEmpty {
                                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange).help("Overlaps another item")
                            }
                        }
                    }
                }
            }
            if let free = summary?.freeSlots, !free.isEmpty {
                let total = free.reduce(0) { $0 + $1.minutes }
                Text("Free time left today: \(total / 60)h \(total % 60)m across \(free.count) block\(free.count == 1 ? "" : "s")")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Button("Open schedule") { openSection(.schedule) }.buttonStyle(.link)
        }
    }

    private var attentionCard: some View {
        Card(title: "Tasks that need attention", icon: "bolt") {
            let items = summary?.attention ?? []
            if items.isEmpty {
                Text((summary?.taskCounts.open ?? 0) == 0 ? "No open tasks. Add one with ⌘N." : "Nothing urgent. Nice work.")
                    .foregroundStyle(.secondary)
            } else {
                VStack(spacing: 6) {
                    ForEach(items) { task in
                        TaskRow(task: task) { complete(task) }
                        if task.id != items.last?.id { Divider() }
                    }
                }
            }
            Button("View all tasks") { openSection(.tasks) }.buttonStyle(.link)
        }
    }

    private var habitsCard: some View {
        Card(title: "Habits", icon: "flame") {
            let today = summary?.habits ?? []
            if today.isEmpty {
                Text("No habits yet.").foregroundStyle(.secondary)
            } else {
                let done = today.filter(\.stats.doneToday).count
                ProgressView(value: Double(done), total: Double(today.count)) {
                    Text("\(done) of \(today.count) done today").font(.caption)
                }
                VStack(spacing: 6) {
                    ForEach(today) { h in
                        HabitCheckRow(habit: h.asHabit, onEdit: { editingHabit = h.asHabit })
                    }
                }
            }
            Button("Open habits") { openSection(.habits) }.buttonStyle(.link)
        }
    }

    private var assignmentsCard: some View {
        Card(title: "Upcoming assignments", icon: "graduationcap") {
            let items = summary?.assignments ?? []
            if items.isEmpty {
                Text("Nothing due in the next two weeks.").foregroundStyle(.secondary)
            } else {
                VStack(spacing: 4) { ForEach(items) { AssignmentRow(assignment: $0, showCourse: true) } }
            }
            Button("Open school") { openSection(.school) }.buttonStyle(.link)
        }
    }

    private var weekCard: some View {
        Card(title: "Insights · this week", icon: "chart.bar") {
            if let w = week {
                HStack(spacing: 18) {
                    insight("\(w.tasksCompleted)", "tasks done", trend(w.tasksCompleted, w.previousWeekTasksCompleted))
                    insight("\(Int(w.habitCompletionRate * 100))%", "habit days", nil)
                    insight(hours(w.minutesByCategory["study"] ?? 0), "studying", nil)
                    insight("\(w.assignmentsCompleted)", "assignments done", nil)
                }
                Chart {
                    ForEach(w.days, id: \.day) { d in
                        BarMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                                y: .value("Tasks", d.tasksCompleted))
                            .foregroundStyle(by: .value("Series", "Tasks done"))
                        if d.habitsTotal > 0 {
                            LineMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                                     y: .value("Habits", Double(d.habitsDone)))
                                .foregroundStyle(by: .value("Series", "Habits done"))
                                .symbol(.circle)
                        }
                    }
                }
                .chartForegroundStyleScale(["Tasks done": Color.accentColor, "Habits done": Color.green])
                .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.abbreviated))) } }
                .frame(height: 130)
                if !w.minutesByCategory.isEmpty {
                    Text("Scheduled: " + w.minutesByCategory.sorted { $0.value > $1.value }
                        .map { "\($0.key.capitalized) \(hours($0.value))" }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let best = w.bestHabit {
                    Text("Most consistent habit: \(best)" + (w.habitToFocusOn.map { ". Could use some love: \($0)." } ?? "."))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Button("Ask for a weekly report") { openSection(.assistant) }.buttonStyle(.link)
            } else {
                ProgressView()
            }
        }
    }

    private func insight(_ value: String, _ label: String, _ trend: String?) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.title3.weight(.semibold)).monospacedDigit()
                if let trend { Text(trend).font(.caption).foregroundStyle(.secondary) }
            }
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
    }

    private func trend(_ now: Int, _ before: Int) -> String? {
        guard before > 0 || now > 0 else { return nil }
        return now == before ? "= last wk" : now > before ? "↑ from \(before)" : "↓ from \(before)"
    }

    private func hours(_ minutes: Int) -> String {
        minutes < 60 ? "\(minutes)m" : String(format: "%.1fh", Double(minutes) / 60)
    }

    private var aiCard: some View {
        Card(title: "AI assistant", icon: "sparkles") {
            if let s = aiStatus {
                HStack(spacing: 8) {
                    StatusDot(ok: s.reachable && s.modelAvailable)
                    Text(s.reachable ? (s.modelAvailable ? "Running · \(s.model)" : "Running · model “\(s.model)” missing")
                                     : "Not running")
                        .font(.headline)
                }
                if let err = s.error, s.reachable { Text(err).font(.caption).foregroundStyle(.secondary) }
            } else {
                HStack { ProgressView().controlSize(.small); Text("Checking Ollama…").foregroundStyle(.secondary) }
            }
            if let aiError { ErrorBanner(message: aiError) { self.aiError = nil } }
            HStack(spacing: 8) {
                Button("Open chat") { openSection(.assistant) }
                Button(checkingAI ? "Checking…" : "Recheck") { Task { await checkAI() } }
                    .disabled(checkingAI || ollamaAction != nil)
                powerButton
            }
            DisclosureGroup("How to start the AI manually") {
                VStack(alignment: .leading, spacing: 6) {
                    Text("sudoAI's AI runs in **Ollama**, a separate app on your Mac.")
                    Text("**1.** Open **Ollama** from Applications (or Spotlight: ⌘ Space, type “Ollama”). A llama icon appears in the menu bar.")
                    Text("**2.** Or in Terminal run `ollama serve` and leave that window open.")
                    Text("**3.** Back here, click **Recheck**. The first answer can take a little longer while the model loads.")
                    Text("**Model missing?** In Terminal: `ollama list` shows installed models; choose one in Settings → AI, or download yours with `ollama pull \(aiStatus?.model ?? "qwen3.5:9b")` (large download).")
                    Text("**Not installed?** Download it from ollama.com/download.")
                    Text("To stop it: click **Kill**, or quit Ollama from its menu-bar icon.")
                }
                .font(.callout).foregroundStyle(.secondary)
                .textSelection(.enabled)
                .padding(.top, 4)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .font(.callout)
        }
    }

    /// The Telegram bot in its own box: disconnecting it leaves the assistant in the app untouched.
    private var telegramCard: some View {
        Card(title: "Telegram bot", icon: "paperplane") {
            if let t = telegram {
                HStack(spacing: 8) {
                    StatusDot(ok: t.configured && t.running && t.error == nil)
                    Text(!t.configured ? "Not set up" : t.running ? "Connected · @\(t.botUsername ?? "bot")" : "Disconnected")
                        .font(.headline)
                }
                Text(!t.configured ? "Add your bot token in Settings → Telegram."
                     : t.running ? (t.paused ? "Paused: only you get answers." : "Answers in Telegram while sudoAI is open.")
                     : "Nobody gets answers in Telegram. The assistant in this app still works.")
                    .font(.caption).foregroundStyle(.secondary)
                if let e = t.error, t.configured { Text(e).font(.caption).foregroundStyle(.orange) }
                HStack(spacing: 8) {
                    if !t.configured {
                        Button("Open Settings") { openSection(.settings) }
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
        var input = TaskInput(task)
        input.status = .completed
        Task {
            do {
                let _: TaskItem = try await api!.patch("/tasks/\(task.id)", input)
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
