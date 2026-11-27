import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSection: (SidebarItem) -> Void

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
                    attentionCard
                    VStack(spacing: 16) {
                        weekCard
                        aiCard
                    }
                    .frame(maxWidth: 360)
                }
                comingNextCard
            }
            .padding(28)
            .frame(maxWidth: 1100, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .navigationTitle("Dashboard")
        .task(id: events.tasksVersion) { await load() }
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
        HStack(spacing: 12) {
            stat("Open tasks", open.count, "tray.full", .blue)
            stat("Due today", dueToday.count, "calendar", .purple)
            stat("Overdue", overdue.count, "exclamationmark.circle", overdue.isEmpty ? .secondary : .orange)
            stat("Done this week", completedThisWeek, "checkmark.circle", .green)
        }
    }

    private func stat(_ label: String, _ value: Int, _ icon: String, _ color: Color) -> some View {
        Card {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(value)").font(.title.weight(.semibold)).monospacedDigit()
                    Text(label).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: icon).font(.title2).foregroundStyle(color)
            }
        }
    }

    private var attentionCard: some View {
        Card(title: "Needs attention", icon: "bolt") {
            if needsAttention.isEmpty {
                Text(open.isEmpty ? "No open tasks. Add one with ⌘N." : "Nothing urgent. Nice work.")
                    .foregroundStyle(.secondary)
            } else {
                VStack(spacing: 6) {
                    ForEach(needsAttention) { task in
                        TaskRow(task: task) { complete(task) }
                        if task.id != needsAttention.last?.id { Divider() }
                    }
                }
            }
            Button("View all tasks") { openSection(.tasks) }.buttonStyle(.link)
        }
    }

    private var weekCard: some View {
        Card(title: "This week", icon: "chart.bar") {
            Chart(completedPerDay, id: \.day) { item in
                BarMark(x: .value("Day", item.day, unit: .day), y: .value("Completed", item.count))
                    .foregroundStyle(Color.accentColor.gradient)
                    .cornerRadius(4)
            }
            .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: .dateTime.weekday(.narrow)) } }
            .chartYAxis { AxisMarks(position: .leading) { _ in AxisGridLine(); AxisValueLabel() } }
            .frame(height: 120)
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

    private var comingNextCard: some View {
        Card(title: "Coming next", icon: "hammer") {
            Text("Today's schedule, upcoming assignments and habit progress will appear here once those sections are built in Phase 4.")
                .foregroundStyle(.secondary)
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

    private var open: [TaskItem] { tasks.filter { $0.status != .completed } }
    private var overdue: [TaskItem] { open.filter(\.isOverdue) }
    private var dueToday: [TaskItem] { open.filter { $0.dueAt.map(Calendar.current.isDateInToday) ?? false } }

    private var needsAttention: [TaskItem] {
        let soon = Date.now.addingTimeInterval(48 * 3600)
        return open
            .filter { $0.isOverdue || ($0.dueAt.map { $0 < soon } ?? false) || $0.priority.rank >= Priority.high.rank }
            .sorted { ($0.dueAt ?? .distantFuture, -$0.priority.rank) < ($1.dueAt ?? .distantFuture, -$1.priority.rank) }
            .prefix(7).map { $0 }
    }

    private var completedThisWeek: Int {
        let start = Calendar.current.dateInterval(of: .weekOfYear, for: .now)?.start ?? .now
        return tasks.filter { ($0.completedAt ?? .distantPast) >= start }.count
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
            tasks = try await api.get("/tasks", query: ["limit": "1000"])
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

/// ⌘N from anywhere. Tasks work now; the other types arrive with their sections.
struct QuickAddSheet: View {
    @Environment(DataEvents.self) private var events
    @Environment(\.dismiss) private var dismiss
    @State private var kind = "Task"

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $kind) {
                ForEach(["Task", "Note", "Habit", "Event"], id: \.self) { Text($0) }
            }
            .pickerStyle(.segmented).labelsHidden().padding([.horizontal, .top])
            if kind == "Task" {
                TaskEditor(task: nil) { events.tasksChanged() }
            } else {
                VStack(spacing: 12) {
                    Text("Adding a \(kind.lowercased()) will be available in Phase 4.").foregroundStyle(.secondary)
                    Button("Close") { dismiss() }.keyboardShortcut(.cancelAction)
                }
                .frame(width: 460, height: 160)
            }
        }
    }
}
