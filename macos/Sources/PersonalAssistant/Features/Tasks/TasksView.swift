import SwiftUI

enum TaskScope: String, CaseIterable, Identifiable {
    case open = "Open", today = "Due today", week = "This week", overdue = "Overdue"
    case inProgress = "In progress", paused = "Paused", completed = "Completed", all = "All"
    var id: String { rawValue }
}

enum TaskSortOption: String, CaseIterable, Identifiable {
    case dueAt = "due_at", priority = "-priority", newest = "-created_at", title = "title"
    var id: String { rawValue }
    var label: String {
        switch self {
        case .dueAt: "Due date"
        case .priority: "Priority"
        case .newest: "Newest"
        case .title: "Title"
        }
    }
}

struct TasksView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events

    @State private var tasks: [TaskItem] = []
    @State private var scope: TaskScope = .open
    @State private var priority: Priority?
    @State private var sort: TaskSortOption = .dueAt
    @State private var search = ""
    @State private var editing: TaskItem?
    @State private var creating = false
    @State private var error: String?
    @State private var loading = false
    @State private var stats: TaskStats?
    @State private var deleting: TaskItem?

    var body: some View {
        VStack(spacing: 0) {
            filterBar
            VStack(alignment: .leading, spacing: Layout.gap) {
            if let stats, stats.tasksTracked > 0 { statsBar(stats) }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if tasks.isEmpty && !loading {
                EmptyState(icon: "checklist", title: search.isEmpty ? "No tasks here" : "No matching tasks",
                           message: search.isEmpty ? "Add one with New Task, or press ⌘N from anywhere." : "Try other words or another filter.",
                           actionTitle: search.isEmpty ? "New Task" : nil, action: { creating = true })
                    .cardBackground()
                Spacer(minLength: 0)
            } else {
                ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(tasks) { task in
                        TaskRow(task: task, onToggle: { toggle(task) })
                            .padding(.horizontal, Space.md).padding(.vertical, Space.xs)
                            .contentShape(Rectangle())
                            .onTapGesture(count: 2) { editing = task }
                            .contextMenu {
                                Button("Edit…") { editing = task }
                                Menu("Priority") {
                                    ForEach(Priority.allCases) { p in Button(p.label) { update(task) { $0.priority = p } } }
                                }
                                Menu("Status") {
                                    ForEach(TaskStatus.allCases) { s in Button(s.label) { update(task) { $0.status = s } } }
                                }
                                if task.hasTrackedTime && task.status != .completed {
                                    Button("Reset Timer") { action(task, "reset-timer") }
                                }
                                Divider()
                                Button("Delete…", role: .destructive) { deleting = task }
                            }
                        if task.id != tasks.last?.id { Divider().padding(.leading, Space.md) }
                    }
                }
                .padding(.vertical, Space.xs)
                .cardBackground()
                }
            }
            }
            .padding(.horizontal, Layout.page).padding(.bottom, Layout.page)
        }
        .navigationTitle("Tasks")
        .task(id: reloadKey) { await load() }
        .sheet(isPresented: $creating) { TaskEditor(task: nil) { events.tasksChanged() } }
        .sheet(item: $editing) { task in TaskEditor(task: task) { events.tasksChanged() } }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }) { delete($0) }
    }

    /// Time-tracking summary across all tasks.
    private func statsBar(_ s: TaskStats) -> some View {
        StatRow {
            StatTile(value: DurationText.text(seconds: s.trackedSeconds), label: "Tracked in total", icon: "timer")
            if let avg = s.averageSeconds {
                StatTile(value: DurationText.text(seconds: avg), label: "Average per finished task", icon: "gauge.with.needle")
            }
            if s.withinEstimate + s.overEstimate > 0 {
                let diff = s.actualMinutesTotal - s.estimatedMinutesTotal
                StatTile(value: "\(s.withinEstimate)/\(s.withinEstimate + s.overEstimate)", label: "Within estimate",
                         icon: "target", color: Theme.info,
                         note: (diff > 0 ? "+" : diff < 0 ? "−" : "") + DurationText.text(seconds: abs(diff) * 60)
                             + (diff > 0 ? " over estimates" : diff < 0 ? " saved" : " exactly on estimates"))
            }
            if s.completedOnTime + s.completedLate > 0 {
                StatTile(value: "\(s.completedOnTime)/\(s.completedOnTime + s.completedLate)",
                         label: "Finished before due", icon: "checkmark.circle", color: Theme.success)
            }
        }
    }

    private var filterBar: some View {
        PageActions {
            SearchField(prompt: "Search tasks", text: $search).frame(maxWidth: 220)
            Picker("Show", selection: $scope) {
                ForEach(TaskScope.allCases) { Text($0.rawValue).tag($0) }
            }
            .frame(maxWidth: 200)
            Picker("Priority", selection: $priority) {
                Text("Any").tag(Priority?.none)
                ForEach(Priority.allCases) { Text($0.label).tag(Priority?.some($0)) }
            }
            .frame(maxWidth: 170)
            Picker("Sort", selection: $sort) {
                ForEach(TaskSortOption.allCases) { Text($0.label).tag($0) }
            }
            .frame(maxWidth: 170)
        } trailing: {
            Text("\(tasks.count) task\(tasks.count == 1 ? "" : "s")").foregroundStyle(.secondary).font(.callout)
            Button { creating = true } label: { Label("New Task", systemImage: "plus") }.primaryAction()
        }
    }

    private var reloadKey: String { "\(scope)|\(String(describing: priority))|\(sort)|\(search)|\(events.tasksVersion)" }

    private func load() async {
        guard let api else { return }
        if !search.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }  // debounce typing
        if Task.isCancelled { return }
        loading = true
        defer { loading = false }
        var q: [String: String?] = ["sort": sort.rawValue, "q": search.isEmpty ? nil : search,
                                    "priority": priority?.rawValue]
        let cal = AppTime.calendar
        let iso = ISO8601DateFormatter()
        switch scope {
        case .open: q["status"] = "open"
        case .overdue: q["status"] = "overdue"
        case .inProgress: q["status"] = "in_progress"
        case .paused: q["status"] = "paused"
        case .completed: q["status"] = "completed"
        case .all: break
        case .today:
            q["status"] = "open"
            q["due_before"] = iso.string(from: cal.date(byAdding: .day, value: 1, to: cal.startOfDay(for: .now))!)
        case .week:
            q["status"] = "open"
            q["due_before"] = iso.string(from: cal.date(byAdding: .day, value: 7, to: cal.startOfDay(for: .now))!)
        }
        do {
            tasks = try await api.get("/tasks", query: q)
            stats = try? await api.get("/tasks/stats")
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// Checkbox: complete (stops the timer and keeps the time) or reopen (back to Paused if time was tracked).
    private func toggle(_ task: TaskItem) {
        action(task, task.status == .completed ? "reopen" : "complete")
    }

    private func action(_ task: TaskItem, _ name: String) {
        Task {
            do {
                let _: TaskItem = try await api!.post("/tasks/\(task.id)/\(name)", [String: String]())
                events.tasksChanged()
            } catch { self.error = error.localizedDescription }
        }
    }

    private func update(_ task: TaskItem, change: (inout TaskInput) -> Void) {
        var input = TaskInput(task)
        change(&input)
        Task {
            do {
                let _: TaskItem = try await api!.patch("/tasks/\(task.id)", input)
                events.tasksChanged()
            } catch { self.error = error.localizedDescription }
        }
    }

    private func delete(_ task: TaskItem) {
        Task {
            do {
                try await api!.delete("/tasks/\(task.id)")
                events.tasksChanged()
            } catch { self.error = error.localizedDescription }
        }
    }
}

extension TaskInput {
    init(_ t: TaskItem) {
        self.init(title: t.title, description: t.description, dueAt: t.dueAt, priority: t.priority,
                  category: t.category, status: t.status, estimatedMinutes: t.estimatedMinutes)
    }
}

struct TaskRow: View {
    let task: TaskItem
    var onToggle: () -> Void
    var showTimer = true

    var body: some View {
        HStack(spacing: 10) {
            Button(action: onToggle) {
                Image(systemName: task.status == .completed ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(task.status == .completed ? Theme.success : .secondary)
            }
            .buttonStyle(.plain)
            .help(task.status == .completed ? "Reopen" : "Mark done")

            VStack(alignment: .leading, spacing: 3) {
                Text(task.title)
                    .strikethrough(task.status == .completed)
                    .foregroundStyle(task.status == .completed ? .secondary : .primary)
                HStack(spacing: Space.sm) {
                    if let due = task.dueAt {
                        Label(due.relativeDue, systemImage: "calendar")
                            .foregroundStyle(task.isOverdue ? Theme.danger : .secondary)
                    }
                    if let mins = task.estimatedMinutes {
                        Label(DurationText.text(seconds: mins * 60), systemImage: "hourglass")
                            .foregroundStyle(.secondary)
                            .help("Estimated time")
                    }
                    if task.status == .completed, task.hasTrackedTime {
                        TimeComparison(task: task, compact: true)
                    }
                    if let c = task.category, !c.isEmpty { Text(c).foregroundStyle(.secondary) }
                }
                .font(.caption)
            }
            Spacer()
            if task.isOverdue { Text("Overdue").font(.caption2.weight(.semibold)).foregroundStyle(Theme.danger) }
            if showTimer && task.status != .completed { TaskTimerControl(task: task) }
            PriorityBadge(priority: task.priority)
        }
        .padding(.vertical, 3)
    }
}

/// Start / Pause / Resume with a live clock. Elapsed time comes from the saved start time, so it is
/// right after the app restarts.
struct TaskTimerControl: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let task: TaskItem
    @State private var busy = false

    var body: some View {
        HStack(spacing: 6) {
            if task.isRunning {
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    HStack(spacing: Space.xs) {
                        Circle().fill(Theme.danger).frame(width: 6, height: 6)
                        Text(DurationText.clock(seconds: task.workedSeconds(at: ctx.date)))
                            .font(.callout.monospacedDigit()).foregroundStyle(over(at: ctx.date) ? Theme.warning : .primary)
                    }
                }
                Button { run("pause") } label: { Image(systemName: "pause.fill") }.help("Pause")
            } else if task.status == .paused || task.hasTrackedTime {
                Text(DurationText.clock(seconds: task.workedSeconds())).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                Button { run("start") } label: { Image(systemName: "play.fill") }.help("Resume")
            } else {
                Button { run("start") } label: { Image(systemName: "play.fill") }.help("Start task (starts the timer)")
            }
        }
        .buttonStyle(.borderless)
        .disabled(busy)
    }

    private func over(at date: Date) -> Bool {
        guard let est = task.estimatedMinutes else { return false }
        return task.workedSeconds(at: date) > est * 60
    }

    private func run(_ action: String) {
        busy = true
        Task {
            defer { busy = false }
            let _: TaskItem? = try? await api?.post("/tasks/\(task.id)/\(action)", [String: String]())
            events.tasksChanged()
        }
    }
}

/// Estimated vs actual: compact ("1h 15m · +15m") in rows, a small table in the editor.
struct TimeComparison: View {
    let task: TaskItem
    var compact = false

    var body: some View {
        let actual = task.workedSeconds()
        if compact {
            if let est = task.estimatedMinutes {
                let diff = actual - est * 60
                Label("\(DurationText.text(seconds: actual)) · \(diff > 0 ? "+" : "−")\(DurationText.text(seconds: abs(diff)))",
                      systemImage: "stopwatch")
                    .foregroundStyle(diff > 0 ? Theme.warning : Theme.success)
                    .help(diff > 0 ? "Took longer than estimated" : "Faster than estimated")
            } else {
                Label(DurationText.text(seconds: actual), systemImage: "stopwatch").foregroundStyle(.secondary)
            }
        } else {
            Grid(alignment: .leading, horizontalSpacing: 24, verticalSpacing: 6) {
                GridRow { Text("Estimated").foregroundStyle(.secondary)
                    Text(task.estimatedMinutes.map { DurationText.text(seconds: $0 * 60) } ?? "Not set") }
                GridRow { Text("Actual").foregroundStyle(.secondary)
                    Text(DurationText.text(seconds: actual) + (task.isRunning ? " (running)" : "")) }
                if let est = task.estimatedMinutes, actual > 0 {
                    let diff = actual - est * 60
                    let pct = Int((Double(abs(diff)) / Double(est * 60) * 100).rounded())
                    GridRow { Text("Difference").foregroundStyle(.secondary)
                        Text((diff > 0 ? "+" : diff < 0 ? "−" : "") + DurationText.text(seconds: abs(diff))) }
                    GridRow { Text("Performance").foregroundStyle(.secondary)
                        Text(diff == 0 ? "Exactly on estimate" : diff > 0 ? "\(pct)% over estimate" : "\(pct)% faster — time saved")
                            .foregroundStyle(diff > 0 ? Theme.warning : Theme.success) }
                }
                if let started = task.firstStartedAt {
                    GridRow { Text("First started").foregroundStyle(.secondary); Text(started.relativeDue) }
                }
            }
            .font(.callout)
        }
    }
}

/// Create (task == nil) or edit a task.
struct TaskEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let task: TaskItem?
    var onSaved: () -> Void

    @State private var input = TaskInput(title: "")
    @State private var hasDue = false
    @State private var due = AppTime.calendar.date(bySettingHour: 17, minute: 0, second: 0, of: .now.addingTimeInterval(86400))!
    @State private var hasEstimate = false
    @State private var estimate = 60
    @State private var error: String?
    @State private var saving = false

    var body: some View {
        Form {
            TextField("Title", text: $input.title, prompt: Text("What needs doing?"))
            TextField("Description", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical)
                .lineLimit(3...8)
            Toggle("Due date", isOn: $hasDue)
            if hasDue { DatePicker("Due", selection: $due) }
            Picker("Priority", selection: $input.priority) {
                ForEach(Priority.allCases) { Text($0.label).tag($0) }
            }
            Picker("Status", selection: $input.status) {
                ForEach(TaskStatus.allCases) { Text($0.label).tag($0) }
            }
            TextField("Category", text: Binding($input.category, default: ""), prompt: Text("e.g. school, home"))
            Toggle("Time estimate", isOn: $hasEstimate)
            if hasEstimate {
                HStack {
                    Stepper("\(DurationText.text(seconds: estimate * 60))", value: $estimate, in: 5...1440, step: 5)
                    Spacer()
                    Menu("Presets") {
                        ForEach([15, 30, 45, 60, 90, 120, 180], id: \.self) { m in
                            Button(DurationText.text(seconds: m * 60)) { estimate = m }
                        }
                    }
                    .fixedSize()
                }
            }
            if let task, task.hasTrackedTime || task.estimatedMinutes != nil {
                Section("Time") { TimeComparison(task: task) }
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(task == nil ? "New Task" : "Edit Task")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button(task == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
        .onAppear {
            guard let task else { return }
            input = TaskInput(task)
            if let d = task.dueAt { hasDue = true; due = d }
            if let m = task.estimatedMinutes { hasEstimate = true; estimate = m }
        }
    }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        var body = input
        body.title = body.title.trimmingCharacters(in: .whitespaces)
        body.dueAt = hasDue ? due : nil
        body.estimatedMinutes = hasEstimate ? estimate : nil
        if body.description?.isEmpty == true { body.description = nil }
        if body.category?.isEmpty == true { body.category = nil }
        do {
            if let task {
                let _: TaskItem = try await api.patch("/tasks/\(task.id)", body)
            } else {
                let _: TaskItem = try await api.post("/tasks", body)
            }
            onSaved()
            dismiss()
        } catch {
            self.error = error.localizedDescription
        }
    }
}

extension Binding where Value == String {
    /// Bridges an optional String to a TextField.
    init(_ source: Binding<String?>, default def: String) {
        self.init(get: { source.wrappedValue ?? def }, set: { source.wrappedValue = $0 })
    }
}
