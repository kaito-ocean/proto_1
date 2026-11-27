import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSection: (SidebarItem) -> Void

    @State private var summary: TodaySummary?
    @State private var tasks: [TaskItem] = []
    @State private var aiStatus: AIStatus?
    @State private var error: String?
    @State private var checkingAI = false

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
                    }
                }
                HStack(alignment: .top, spacing: 16) {
                    weekCard
                    aiCard.frame(maxWidth: 360)
                }
            }
            .padding(28)
            .frame(maxWidth: 1180, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .navigationTitle("Dashboard")
        .task(id: events.dataVersion) { await load() }
        .task { await checkAI() }
    }

    // MARK: Sections

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(greeting).font(.largeTitle.weight(.semibold))
            Text(Date.now.formatted(date: .complete, time: .omitted)).foregroundStyle(.secondary)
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
    }

    private func stat(_ label: String, _ value: String, _ icon: String, _ color: Color) -> some View {
        Card {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text(value).font(.title.weight(.semibold)).monospacedDigit()
                    Text(label).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: icon).font(.title2).foregroundStyle(color)
            }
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
                            Text(item.startAt.formatted(date: .omitted, time: .shortened))
                                .font(.callout.monospacedDigit()).foregroundStyle(.secondary).frame(width: 72, alignment: .leading)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(item.title).strikethrough(item.completed)
                                    .foregroundStyle(item.endAt < .now ? .secondary : .primary)
                                Text([item.isClass ? "Class" : item.category?.capitalized, item.location,
                                      "until \(item.endAt.formatted(date: .omitted, time: .shortened))"]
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
                        HabitCheckRow(habit: h.asHabit)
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
        Card(title: "This week", icon: "chart.bar") {
            Chart(completedPerDay, id: \.day) { item in
                BarMark(x: .value("Day", item.day, unit: .day), y: .value("Completed", item.count))
                    .foregroundStyle(Color.accentColor.gradient)
                    .cornerRadius(4)
            }
            .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: .dateTime.weekday(.abbreviated)) } }
            .chartYAxis { AxisMarks(position: .leading) { _ in AxisGridLine(); AxisValueLabel() } }
            .frame(height: 130)
            Text("Tasks completed per day, last 7 days").font(.caption).foregroundStyle(.secondary)
        }
    }

    private var aiCard: some View {
        Card(title: "AI assistant", icon: "sparkles") {
            if let s = aiStatus {
                HStack(spacing: 8) {
                    StatusDot(ok: s.reachable && s.modelAvailable)
                    Text(s.reachable ? (s.modelAvailable ? "Ready · \(s.model)" : "Model missing") : "Ollama not running")
                }
                if let err = s.error { Text(err).font(.caption).foregroundStyle(.secondary) }
            } else {
                HStack { ProgressView().controlSize(.small); Text("Checking Ollama…").foregroundStyle(.secondary) }
            }
            HStack {
                Button("Open chat") { openSection(.assistant) }
                Button(checkingAI ? "Checking…" : "Recheck") { Task { await checkAI() } }.disabled(checkingAI)
            }
        }
    }

    // MARK: Data

    private var greeting: String {
        switch Calendar.current.component(.hour, from: .now) {
        case 5..<12: "Good morning"
        case 12..<17: "Good afternoon"
        case 17..<22: "Good evening"
        default: "Hello, night owl"
        }
    }

    private var completedPerDay: [(day: Date, count: Int)] {
        let cal = Calendar.current
        let today = cal.startOfDay(for: .now)
        return (0..<7).reversed().map { offset in
            let day = cal.date(byAdding: .day, value: -offset, to: today)!
            let count = tasks.filter { $0.completedAt.map { cal.isDate($0, inSameDayAs: day) } ?? false }.count
            return (day, count)
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            let weekAgo = Calendar.current.date(byAdding: .day, value: -7, to: .now)!
            async let s: TodaySummary = api.get("/dashboard/today")
            async let t: [TaskItem] = api.get("/tasks", query: ["status": "completed", "limit": "1000",
                                                               "sort": "-created_at"])
            let (sum, done) = try await (s, t)
            summary = sum
            tasks = done.filter { ($0.completedAt ?? .distantPast) >= weekAgo }
            error = nil
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func checkAI() async {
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
            switch kind {
            case "Task": TaskEditor(task: nil) { events.tasksChanged() }
            case "Event": EventEditor(event: nil, start: nil) { events.dataChanged() }
            case "Habit": HabitEditor(habit: nil) { events.dataChanged() }
            default: noteForm
            }
        }
    }

    private var noteForm: some View {
        Form {
            TextField("Note title", text: $noteTitle)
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
