import SwiftUI

extension TaskInput {
    init(_ t: TaskItem) {
        self.init(title: t.title, description: t.description, dueAt: t.dueAt, priority: t.priority,
                  category: t.category, status: t.status, estimatedMinutes: t.estimatedMinutes, projectId: t.projectId)
    }
}

struct TaskRow: View {
    let task: TaskItem
    var onToggle: () -> Void
    var showTimer = true
    var reason: String? = nil              // e.g. "Due today 5:00 PM" (Dashboard priorities); replaces "Overdue"
    var reasonColor: Color = Theme.textSecondary

    var body: some View {
        HStack(spacing: Space.md) {
            Button(action: onToggle) {
                Image(systemName: task.status == .completed ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(task.status == .completed ? Theme.accent : .secondary)
            }
            .buttonStyle(.press)
            .help(task.status == .completed ? "Reopen" : "Complete")
            .accessibilityLabel(task.status == .completed ? "Reopen “\(task.title)”" : "Complete “\(task.title)”")

            VStack(alignment: .leading, spacing: Space.xs) {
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
                            .accessibilityLabel("Estimated \(DurationText.text(seconds: mins * 60))")
                    }
                    if task.status == .completed, task.hasTrackedTime {
                        TimeComparison(task: task, compact: true)
                    }
                    if let p = task.project {
                        HStack(spacing: Space.xs) {
                            Circle().fill(EventColor.named(p.color)).frame(width: 7, height: 7)
                            Text(p.name)
                        }
                        .foregroundStyle(.secondary)
                    }
                }
                .font(.captionText)
            }
            Spacer()
            if let reason {
                StatusBadge(text: reason, color: reasonColor)
            } else if task.isOverdue {
                Text("Overdue").font(.badge).foregroundStyle(Theme.danger)
            }
            if showTimer && task.status != .completed { TaskTimerControl(task: task) }
            PriorityBadge(priority: task.priority)
        }
        .padding(.vertical, Space.xs)
    }
}

/// Start / Pause / Resume with a live clock. Elapsed time comes from the saved start time, so it is
/// right after the app restarts.
struct TaskTimerControl: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let task: TaskItem
    @State private var busy = false
    @State private var failed: String?

    var body: some View {
        HStack(spacing: Space.sm) {
            if let failed {
                // Shown beside the button, so Try Again is the same click; VoiceOver reads it out.
                Label(failed, systemImage: "exclamationmark.circle.fill").font(.captionText).foregroundStyle(Theme.warning)
                    .lineLimit(1)
            }
            if task.isRunning {
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    let over = over(at: ctx.date)
                    HStack(spacing: Space.xs) {
                        Circle().fill(Theme.danger).frame(width: 6, height: 6).accessibilityHidden(true)
                        Text(DurationText.clock(seconds: task.workedSeconds(at: ctx.date)))
                            .font(.secondaryText.monospacedDigit()).foregroundStyle(over ? Theme.warning : .primary)
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("Timer running" + (over ? ", over the estimate" : ""))
                }
                Button { run("pause") } label: { Image(systemName: "pause.fill") }
                    .help("Pause timer").accessibilityLabel("Pause timer")
            } else if task.status == .paused || task.hasTrackedTime {
                Text(DurationText.clock(seconds: task.workedSeconds())).font(.secondaryText.monospacedDigit()).foregroundStyle(.secondary)
                Button { run("start") } label: { Image(systemName: "play.fill") }
                    .help("Resume timer").accessibilityLabel("Resume timer")
            } else {
                Button { run("start") } label: { Image(systemName: "play.fill") }
                    .help("Start timer").accessibilityLabel("Start timer")
            }
        }
        .buttonStyle(.borderless)
        .disabled(busy)
        .onChange(of: failed) { _, v in if let v { AccessibilityNotification.Announcement(v).post() } }
    }

    private func over(at date: Date) -> Bool {
        guard let est = task.estimatedMinutes else { return false }
        return task.workedSeconds(at: date) > est * 60
    }

    private func run(_ action: String) {
        busy = true
        Task {
            defer { busy = false }
            guard let api else { return }
            do {
                let _: TaskItem = try await api.post("/tasks/\(task.id)/\(action)", [String: String]())
                failed = nil
                events.tasksChanged()
            } catch {
                failed = action == "pause" ? "Couldn’t pause. Try again." : "Couldn’t start. Try again."
            }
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
            Grid(alignment: .leading, horizontalSpacing: Space.xl, verticalSpacing: Space.sm) {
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
            .font(.secondaryText)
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
    @State private var projects: [TodoProject] = []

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
            Picker("Project", selection: $input.projectId) {
                Text("Inbox").tag(Int?.none)
                ForEach(projects) { Text($0.name).tag(Int?.some($0.id)) }
            }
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
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await save() } })
            }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(task == nil ? "New Task" : "Edit Task")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button { Task { await save() } } label: { LoadingLabel(title: task == nil ? "Add" : "Save", loading: saving) }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
        .task { projects = (try? await api?.get("/tasks/projects")) ?? [] }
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
            self.error = "Couldn’t save “\(body.title)”. Check the details, then try again. (\(error.localizedDescription))"
        }
    }
}

extension Binding where Value == String {
    /// Bridges an optional String to a TextField.
    init(_ source: Binding<String?>, default def: String) {
        self.init(get: { source.wrappedValue ?? def }, set: { source.wrappedValue = $0 })
    }
}
