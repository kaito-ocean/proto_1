import SwiftUI

/// Details panel for the selected task: everything editable in place, saved as you go.
struct TodoInspector: View {
    @Bindable var store: TodoStore
    let task: TaskItem

    @State private var title = ""
    @State private var notes = ""
    @State private var newStep = ""
    @State private var newTag = ""
    @State private var suggestedSteps: [String] = []
    @State private var pickedSteps: Set<String> = []
    @State private var suggestingSteps = false
    @State private var prioritySuggestion: PrioritySuggestion?
    @State private var suggestingPriority = false
    @State private var stepsError: String?
    @State private var priorityError: String?
    @FocusState private var focus: Field?
    enum Field: Hashable { case title, notes, step, tag, sub(Int) }

    var body: some View {
        VStack(spacing: 0) {
            header
            Rectangle().fill(Theme.line).frame(height: 1)
            ScrollView {
                VStack(alignment: .leading, spacing: Space.lg) {
                    notesField
                    properties
                    subtasks
                    time
                    footer
                }
                .padding(Layout.cardPadding)
            }
        }
        .background(Theme.surface)
        .onAppear { title = task.title; notes = task.description ?? "" }
        .onChange(of: focus) { old, _ in commit(old) }
        .onDisappear { commit(.title); commit(.notes) }
    }

    // MARK: header

    private var header: some View {
        HStack(alignment: .top, spacing: Space.sm) {
            TodoCheckbox(done: task.isDone, priority: task.priority, size: 20, name: task.title) { store.toggle(task) }
                .padding(.top, Space.xs)
            TextField("Title", text: $title, axis: .vertical)
                .textFieldStyle(.plain)
                .font(.sectionTitle)
                .lineLimit(1...4)
                .focused($focus, equals: .title)
                .onSubmit { commit(.title) }
            Menu { TodoTaskMenu(task: task, store: store) } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .help("More actions").accessibilityLabel("More actions")
            IconButton(icon: "xmark", help: "Close details") { store.selectedId = nil; store.detached = nil }
        }
        .padding(.horizontal, Layout.cardPadding).padding(.vertical, Space.md)
    }

    private var notesField: some View {
        TextField("Notes", text: $notes, prompt: Text("Add notes…"), axis: .vertical)
            .textFieldStyle(.plain)
            .lineLimit(3...12)
            .focused($focus, equals: .notes)
            .padding(Space.sm)
            .insetBackground()
    }

    // MARK: properties

    private var properties: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Overline("Details")
            Grid(alignment: .leading, horizontalSpacing: Space.md, verticalSpacing: Space.sm) {
                GridRow {
                    label("Due", "calendar")
                    dueEditor
                }
                GridRow {
                    label("Priority", "flag")
                    // Picker and Suggest side by side, or stacked when the details panel is narrow.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Space.xs) { priorityPicker; suggestPriorityButton }
                        VStack(alignment: .leading, spacing: Space.xs) { priorityPicker; suggestPriorityButton }
                    }
                }
                if let priorityError {
                    GridRow {
                        ErrorBanner(message: priorityError, onDismiss: { self.priorityError = nil },
                                    onRetry: { Task { await suggestPriority() } })
                            .gridCellColumns(2)
                    }
                }
                if let s = prioritySuggestion {
                    GridRow {
                        Color.clear.gridCellUnsizedAxes([.horizontal, .vertical])
                        VStack(alignment: .leading, spacing: Space.xs) {
                            HStack(spacing: Space.xs) {
                                StatusBadge(text: s.label, color: s.priority.tint, icon: "flag.fill")
                                if s.priority != task.priority {
                                    Button("Apply") { store.update(task.id, ["priority": .string(s.priority.rawValue)]); prioritySuggestion = nil }
                                        .controlSize(.small).secondaryAction()
                                } else {
                                    Text("Already set").font(.captionText).foregroundStyle(Theme.textSecondary)
                                }
                                Spacer(minLength: 0)
                                IconButton(icon: "xmark", help: "Dismiss suggestion") { prioritySuggestion = nil }
                                    .padding(-Space.xs)
                            }
                            if !s.reason.isEmpty {
                                Text(s.reason).font(.captionText).foregroundStyle(Theme.textSecondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .padding(Space.sm)
                        .tintedPanel(Theme.ai, radius: Radius.md)
                    }
                }
                GridRow {
                    label("Project", "folder")
                    Picker("Project", selection: Binding(get: { task.projectId }, set: { store.move(task, to: $0) })) {
                        Text("Inbox").tag(Int?.none)
                        ForEach(store.projects) { Text($0.name).tag(Int?.some($0.id)) }
                    }
                    .labelsHidden()  // not fixedSize: a long project name shrinks instead of running out of the panel
                }
                GridRow {
                    label("Repeat", "repeat")
                    Picker("Repeat", selection: Binding(get: { task.repeat }, set: { v in
                        store.update(task.id, ["repeat": v.map { .string($0) } ?? .null, "repeat_every": .null])
                        if v != nil && task.dueAt == nil { store.quickDue(task, days: 0) }  // a repeat needs a start date
                    })) {
                        Text("Never").tag(String?.none)
                        ForEach(RepeatRule.allCases) { Text($0.label).tag(String?.some($0.rawValue)) }
                    }
                    .labelsHidden().fixedSize()
                }
                GridRow(alignment: .top) {
                    label("Reminder", "bell")
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Picker("Reminder", selection: Binding(get: { task.remindMinutes },
                                                              set: { store.update(task.id, ["remind_minutes": $0.map { .int($0) } ?? .null]) })) {
                            ForEach(ReminderChoice.options, id: \.1) { Text($0.1).tag($0.0) }
                        }
                        .labelsHidden().fixedSize()
                        .disabled(task.dueAt == nil)
                        // Shown, not only in a tooltip (a disabled control's tooltip is easy to miss).
                        if task.dueAt == nil {
                            Text("Set a due date first.").font(.captionText).foregroundStyle(Theme.textMuted)
                        } else if task.remindMinutes != nil {
                            Text("On this Mac, and on Telegram if it’s on.").font(.captionText).foregroundStyle(Theme.textMuted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                GridRow(alignment: .top) {
                    label("Tags", "number")
                    tags
                }
            }
        }
    }

    private func label(_ text: String, _ icon: String) -> some View {
        Label(text, systemImage: icon).font(.label).foregroundStyle(Theme.textSecondary)
            .frame(width: 92, alignment: .leading)
    }

    private var priorityPicker: some View {
        Picker("Priority", selection: Binding(get: { task.priority },
                                              set: { store.update(task.id, ["priority": .string($0.rawValue)]) })) {
            ForEach(Priority.allCases.reversed()) { Text($0.label).tag($0) }
        }
        .labelsHidden().fixedSize()
    }

    private var suggestPriorityButton: some View {
        Button { Task { await suggestPriority() } } label: {
            LoadingLabel(title: "Suggest", icon: "sparkles", loading: suggestingPriority)
        }
        .tertiaryAction().controlSize(.small).disabled(suggestingPriority)
        .accessibilityLabel("Suggest a priority")
        .fixedSize()
    }

    @ViewBuilder private var dueEditor: some View {
        if let due = task.dueAt {
            // Date and its remove button on one line, the time under it: both pickers side by side don't fit the
            // 300 pt details panel.
            VStack(alignment: .leading, spacing: Space.xs) {
                HStack(spacing: Space.xs) {
                    DatePicker("Due date", selection: Binding(get: { due }, set: { store.setDue(task, merge(day: $0, into: due), hasTime: !task.isDateOnly) }),
                               displayedComponents: .date)
                        .labelsHidden().fixedSize()
                    IconButton(icon: "xmark.circle", help: "Remove due date") { store.setDue(task, nil, hasTime: false) }
                }
                if !task.isDateOnly {
                    DatePicker("Due time", selection: Binding(get: { due }, set: { store.setDue(task, $0, hasTime: true) }),
                               displayedComponents: .hourAndMinute)
                        .labelsHidden().fixedSize()
                }
                Button(task.isDateOnly ? "Add a time" : "Remove time") {
                    let cal = AppTime.calendar
                    if task.isDateOnly {
                        store.setDue(task, cal.date(bySettingHour: 17, minute: 0, second: 0, of: due), hasTime: true)
                    } else {
                        store.setDue(task, cal.startOfDay(for: due), hasTime: false)
                    }
                }
                .tertiaryAction().controlSize(.small)
                if task.isOverdue { Text("Overdue").font(.badge).foregroundStyle(Theme.danger) }
            }
        } else {
            Menu("Add date") {
                Button("Today") { store.quickDue(task, days: 0) }
                Button("Tomorrow") { store.quickDue(task, days: 1) }
                Button("In a Week") { store.quickDue(task, days: 7) }
            }
            .fixedSize()
        }
    }

    private func merge(day: Date, into old: Date) -> Date {
        let cal = AppTime.calendar
        let t = cal.dateComponents([.hour, .minute], from: old)
        return cal.date(bySettingHour: t.hour ?? 0, minute: t.minute ?? 0, second: 0, of: day) ?? day
    }

    private var tags: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if let list = task.tags, !list.isEmpty {
                FlowTags(tags: list) { tag in
                    store.update(task.id, ["tags": .array(list.filter { $0 != tag }.map { .string($0) })])
                }
            }
            TextField("Add tag", text: $newTag, prompt: Text("Add tag"))
                .textFieldStyle(.roundedBorder).controlSize(.small).frame(maxWidth: 140)
                .focused($focus, equals: .tag)
                .onSubmit {
                    let t = newTag.trimmingCharacters(in: .whitespaces).trimmingCharacters(in: CharacterSet(charactersIn: "#")).lowercased()
                    guard !t.isEmpty else { return }
                    let list = task.tags ?? []
                    if !list.contains(t) { store.update(task.id, ["tags": .array((list + [t]).map { .string($0) })]) }
                    newTag = ""
                }
        }
    }

    // MARK: subtasks

    private var subtasks: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack {
                Overline("Subtasks")
                if !task.steps.isEmpty {
                    Text("\(task.stepsDone) of \(task.steps.count)").font(.captionText.monospacedDigit()).foregroundStyle(Theme.textSecondary)
                }
                Spacer()
                Button { Task { await suggestSteps() } } label: {
                    LoadingLabel(title: "Suggest Steps", icon: "sparkles", loading: suggestingSteps)
                }
                .tertiaryAction().controlSize(.small).disabled(suggestingSteps)
            }
            if !task.steps.isEmpty {
                ProgressView(value: Double(task.stepsDone), total: Double(task.steps.count))
                    .tint(task.stepsDone == task.steps.count ? Theme.success : Theme.accent)
                    .accessibilityHidden(true)  // "2 of 5" beside the heading says the same
            }
            ForEach(task.steps) { s in SubtaskRow(task: task, sub: s, store: store) }
            HStack(spacing: Space.sm) {
                Image(systemName: "plus").foregroundStyle(Theme.textMuted).frame(width: 15).accessibilityHidden(true)
                TextField("Add a step", text: $newStep, prompt: Text("Add a step"))
                    .textFieldStyle(.plain)
                    .focused($focus, equals: .step)
                    .onSubmit {
                        let t = newStep.trimmingCharacters(in: .whitespaces)
                        guard !t.isEmpty else { return }
                        store.addSubtasks(task, [t])
                        newStep = ""
                        focus = .step
                    }
            }
            .padding(.vertical, Space.xxs)
            if let stepsError {
                ErrorBanner(message: stepsError, onDismiss: { self.stepsError = nil }, onRetry: { Task { await suggestSteps() } })
            }
            if !suggestedSteps.isEmpty { suggestions }
        }
    }

    private var suggestions: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Label("Suggested steps", systemImage: "sparkles").font(.label).foregroundStyle(Theme.ai)
            ForEach(suggestedSteps, id: \.self) { s in
                Toggle(s, isOn: Binding(get: { pickedSteps.contains(s) },
                                        set: { if $0 { pickedSteps.insert(s) } else { pickedSteps.remove(s) } }))
                    .toggleStyle(.checkbox)
            }
            HStack {
                Button("Add ^[\(pickedSteps.count) Step](inflect: true)") {
                    store.addSubtasks(task, suggestedSteps.filter { pickedSteps.contains($0) })
                    suggestedSteps = []
                }
                .primaryAction().controlSize(.small).disabled(pickedSteps.isEmpty)
                Button("Dismiss") { suggestedSteps = [] }.controlSize(.small)
            }
            .padding(.top, Space.xs)
        }
        .padding(Space.sm)
        .tintedPanel(Theme.ai, radius: Radius.md)
    }

    // MARK: time

    private var time: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Overline("Time")
            HStack {
                Menu {
                    Button("None") { store.update(task.id, ["estimated_minutes": .null]) }
                    ForEach([15, 30, 45, 60, 90, 120, 180, 240], id: \.self) { m in
                        Button(DurationText.text(seconds: m * 60)) { store.update(task.id, ["estimated_minutes": .int(m)]) }
                    }
                } label: {
                    Label(task.estimatedMinutes.map { "Estimate: " + DurationText.text(seconds: $0 * 60) } ?? "Add estimate",
                          systemImage: "hourglass")
                }
                .fixedSize()
                Spacer()
                if !task.isDone { TaskTimerControl(task: task) }
            }
            if task.hasTrackedTime || task.estimatedMinutes != nil {
                TimeComparison(task: task).padding(Space.sm).frame(maxWidth: .infinity, alignment: .leading).insetBackground()
            }
        }
    }

    private var footer: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Rectangle().fill(Theme.line).frame(height: 1)
            Text("Created \(task.createdAt.relativeDue) · Updated \(task.updatedAt.relativeDue)"
                 + (task.completedAt.map { " · Completed \($0.relativeDue)" } ?? ""))
                .font(.captionText).foregroundStyle(Theme.textMuted)
            HStack {
                Button { store.duplicate(task) } label: { Label("Duplicate", systemImage: "plus.square.on.square") }
                    .controlSize(.small)
                Spacer()
                Button(role: .destructive) { store.delete(task) } label: { Label("Delete", systemImage: "trash") }
                    .controlSize(.small)
            }
        }
    }

    // MARK: saving & AI

    private func commit(_ field: Field?) {
        switch field {
        case .title:
            let t = title.trimmingCharacters(in: .whitespacesAndNewlines)
            if t.isEmpty { title = task.title } else if t != task.title { store.update(task.id, ["title": .string(t)]) }
        case .notes:
            let n = notes.trimmingCharacters(in: .whitespacesAndNewlines)
            if n != (task.description ?? "") { store.update(task.id, ["description": n.isEmpty ? .null : .string(n)]) }
        default: break
        }
    }

    private func suggestSteps() async {
        guard let api = store.api else { return }
        suggestingSteps = true
        defer { suggestingSteps = false }
        do {
            let r: StepSuggestions = try await api.post("/tasks/\(task.id)/suggest-subtasks", [String: String]())
            suggestedSteps = r.steps
            pickedSteps = Set(r.steps)
            stepsError = r.steps.isEmpty ? "The local AI didn’t suggest any steps. Try again, or add steps yourself." : nil
        } catch {
            stepsError = "Couldn’t suggest steps. Check that the local AI is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func suggestPriority() async {
        guard let api = store.api else { return }
        suggestingPriority = true
        defer { suggestingPriority = false }
        do {
            prioritySuggestion = try await api.post("/tasks/\(task.id)/suggest-priority", [String: String]())
            priorityError = nil
        } catch {
            priorityError = "Couldn’t suggest a priority. Check that the local AI is running, then try again. (\(error.localizedDescription))"
        }
    }
}

/// One checklist step: tick, rename in place, delete on hover.
struct SubtaskRow: View {
    let task: TaskItem
    let sub: Subtask
    let store: TodoStore
    @State private var title = ""
    @State private var hovering = false
    @FocusState private var editing: Bool

    var body: some View {
        HStack(spacing: Space.sm) {
            TodoCheckbox(done: sub.done, priority: .medium, size: 15, name: sub.title) { store.setSubtask(task, sub, done: !sub.done) }
            TextField("Step", text: $title)
                .textFieldStyle(.plain)
                .strikethrough(sub.done, color: Theme.textMuted)
                .foregroundStyle(sub.done ? Theme.textMuted : Theme.textPrimary)
                .focused($editing)
                .onSubmit(save)
                .onChange(of: editing) { _, now in if !now { save() } }
            if hovering || editing {  // also while editing the step, so it isn't mouse-only
                IconButton(icon: "trash", help: "Delete step", role: .destructive) { store.deleteSubtask(task, sub) }
                    .padding(-Space.xs)
            }
        }
        .padding(.vertical, 1)
        .onHover { hovering = $0 }
        .contextMenu {
            Button("Delete Step", role: .destructive) { store.deleteSubtask(task, sub) }
        }
        .accessibilityAction(named: "Delete step") { store.deleteSubtask(task, sub) }
        .onAppear { title = sub.title }
        .onChange(of: sub.title) { _, v in title = v }
    }

    private func save() {
        let t = title.trimmingCharacters(in: .whitespaces)
        if t.isEmpty { title = sub.title } else if t != sub.title { store.setSubtask(task, sub, title: t) }
    }
}

/// Tag chips that wrap; click × to remove.
struct FlowTags: View {
    let tags: [String]
    let remove: (String) -> Void

    var body: some View {
        FlowLayout(spacing: Space.xs) {
            ForEach(tags, id: \.self) { t in
                HStack(spacing: Space.xxs) {
                    Text("#\(t)")
                    Button { remove(t) } label: {
                        Image(systemName: "xmark").font(.system(size: 8, weight: .bold))
                            .padding(Space.xxs).contentShape(Rectangle())  // a little more to click than the glyph
                    }
                    .buttonStyle(.press).help("Remove tag").accessibilityLabel("Remove tag \(t)")
                }
                .font(.badge)
                .padding(.horizontal, Space.sm).padding(.vertical, Space.xxs)
                .foregroundStyle(Theme.textSecondary)
                .background(Theme.surfaceSecondary, in: Capsule())
            }
        }
    }
}

