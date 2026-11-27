import SwiftUI

enum TaskScope: String, CaseIterable, Identifiable {
    case open = "Open", today = "Due today", week = "This week", overdue = "Overdue"
    case inProgress = "In progress", completed = "Completed", all = "All"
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

    var body: some View {
        VStack(spacing: 0) {
            filterBar
            if let error { ErrorBanner(message: error) { self.error = nil }.padding(.horizontal) }
            if tasks.isEmpty && !loading {
                ContentUnavailableView(search.isEmpty ? "No tasks here" : "No matching tasks",
                                       systemImage: "checklist",
                                       description: Text(search.isEmpty ? "Click New task, or press ⌘N from anywhere." : ""))
            } else {
                List {
                    ForEach(tasks) { task in
                        TaskRow(task: task, onToggle: { toggle(task) })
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
                                Divider()
                                Button("Delete", role: .destructive) { delete(task) }
                            }
                    }
                }
                .listStyle(.inset).themedScroll()
            }
        }
        .navigationTitle("Tasks")
        .task(id: reloadKey) { await load() }
        .sheet(isPresented: $creating) { TaskEditor(task: nil) { events.tasksChanged() } }
        .sheet(item: $editing) { task in TaskEditor(task: task) { events.tasksChanged() } }
    }

    private var filterBar: some View {
        HStack(spacing: 12) {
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
            Spacer()
            Text("\(tasks.count) task\(tasks.count == 1 ? "" : "s")").foregroundStyle(.secondary).font(.callout)
            Button { creating = true } label: { Label("New task", systemImage: "plus") }
        }
        .padding(.horizontal).padding(.vertical, 10)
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
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func toggle(_ task: TaskItem) {
        update(task) { $0.status = task.status == .completed ? .notStarted : .completed }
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

    var body: some View {
        HStack(spacing: 10) {
            Button(action: onToggle) {
                Image(systemName: task.status == .completed ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(task.status == .completed ? Color.green : .secondary)
            }
            .buttonStyle(.plain)
            .help(task.status == .completed ? "Mark not done" : "Mark done")

            VStack(alignment: .leading, spacing: 3) {
                Text(task.title)
                    .strikethrough(task.status == .completed)
                    .foregroundStyle(task.status == .completed ? .secondary : .primary)
                HStack(spacing: 8) {
                    if let due = task.dueAt {
                        Label(due.relativeDue, systemImage: "calendar")
                            .foregroundStyle(task.isOverdue ? .red : .secondary)
                    }
                    if let mins = task.estimatedMinutes {
                        Label(mins >= 60 ? String(format: "%.1fh", Double(mins) / 60) : "\(mins)m", systemImage: "clock")
                            .foregroundStyle(.secondary)
                    }
                    if task.status == .inProgress { Text("In progress").foregroundStyle(.blue) }
                    if let c = task.category, !c.isEmpty { Text(c).foregroundStyle(.secondary) }
                }
                .font(.caption)
            }
            Spacer()
            if task.isOverdue { Text("Overdue").font(.caption2.weight(.semibold)).foregroundStyle(.red) }
            PriorityBadge(priority: task.priority)
        }
        .padding(.vertical, 3)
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
                Stepper("\(estimate) minutes", value: $estimate, in: 5...600, step: 15)
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 460)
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
