import SwiftUI

/// One task: priority-coloured checkbox, title, and a quiet line of details. Timer and estimates live in the
/// details panel, so rows stay clean.
struct TodoRow: View {
    let task: TaskItem
    @Bindable var store: TodoStore
    @State private var hovering = false

    private var ticked: Bool { task.isDone || store.justCompleted.contains(task.id) }
    private var selected: Bool { store.selectedId == task.id }

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            TodoCheckbox(done: ticked, priority: task.priority) { store.toggle(task) }
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(task.title)
                    .font(.rowTitle)
                    .strikethrough(ticked, color: Theme.textMuted)
                    .foregroundStyle(ticked ? Theme.textMuted : Theme.textPrimary)
                    .lineLimit(2)
                meta
            }
            Spacer(minLength: Space.sm)
            if task.isRunning {
                Image(systemName: "timer").font(.system(size: IconSize.small, weight: .semibold))
                    .foregroundStyle(Theme.danger).help("Timer running")
            }
            if task.priority.rank >= Priority.high.rank && !ticked {
                Image(systemName: "flag.fill").font(.system(size: IconSize.small)).foregroundStyle(task.priority.tint)
                    .help("\(task.priority.label) priority")
            }
        }
        .padding(.horizontal, Space.sm).padding(.vertical, Space.sm)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(selected ? Theme.selected : hovering ? Theme.hover : .clear,
                    in: RoundedRectangle(cornerRadius: Radius.md, style: .continuous))
        .onHover { hovering = $0 }
        .pressable(spokenSummary) { store.selectedId = selected ? nil : task.id; store.detached = nil }
        .contextMenu { TodoTaskMenu(task: task, store: store) }
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityAction(named: ticked ? "Reopen" : "Complete") { store.toggle(task) }
    }

    /// What VoiceOver reads for the row: everything the colours and icons show (done, overdue, priority, repeat…).
    private var spokenSummary: String {
        var parts = [task.title]
        if ticked { parts.append("done") }
        if task.priority.rank >= Priority.high.rank && !ticked { parts.append("\(task.priority.label) priority") }
        if let due = task.dueLabel { parts.append(task.isOverdue && !ticked ? "overdue, due \(due)" : "due \(due)") }
        if let r = RepeatRule.label(task.repeat, every: task.repeatEvery) { parts.append(r) }
        if task.remindMinutes != nil, !ticked { parts.append("reminder \(ReminderChoice.label(task.remindMinutes))") }
        if !task.steps.isEmpty { parts.append("\(task.stepsDone) of \(task.steps.count) steps done") }
        if !(task.description ?? "").isEmpty { parts.append("has notes") }
        if store.place.projectId == nil, let p = task.project { parts.append(p.name) }
        parts += (task.tags ?? []).map { "tag \($0)" }
        if task.isRunning { parts.append("timer running") }
        return parts.joined(separator: ", ")
    }

    @ViewBuilder private var meta: some View {
        let showProject = store.place.projectId == nil && task.project != nil
        let hasMeta = task.dueAt != nil || task.repeat != nil || !task.steps.isEmpty || showProject
            || !(task.tags ?? []).isEmpty || !(task.description ?? "").isEmpty || task.remindMinutes != nil
        if hasMeta {
            HStack(spacing: Space.md) {
                if let due = task.dueLabel {
                    Label(due, systemImage: task.isOverdue ? "exclamationmark.circle" : "calendar")
                        .foregroundStyle(task.isOverdue && !ticked ? Theme.danger : Theme.textSecondary)
                }
                if task.repeat != nil {
                    Image(systemName: "repeat").foregroundStyle(Theme.textSecondary)
                        .help(RepeatRule.label(task.repeat, every: task.repeatEvery) ?? "Repeats")
                }
                if task.remindMinutes != nil, !ticked {
                    Image(systemName: "bell").foregroundStyle(Theme.textSecondary).help(ReminderChoice.label(task.remindMinutes))
                }
                if !task.steps.isEmpty {
                    Label("\(task.stepsDone) of \(task.steps.count)", systemImage: "checklist")
                        .foregroundStyle(task.stepsDone == task.steps.count ? Theme.success : Theme.textSecondary)
                }
                if !(task.description ?? "").isEmpty {
                    Image(systemName: "note.text").foregroundStyle(Theme.textMuted).help("Has notes")
                }
                if showProject, let p = task.project {
                    HStack(spacing: Space.xs) {
                        Circle().fill(EventColor.named(p.color)).frame(width: 7, height: 7)
                        Text(p.name)
                    }
                    .foregroundStyle(Theme.textSecondary)
                }
                ForEach(task.tags ?? [], id: \.self) { Text("#\($0)").foregroundStyle(Theme.textMuted) }
            }
            .font(.captionText)
            .lineLimit(1)
        }
    }
}

/// Round checkbox: ring in the priority colour (neutral for Normal/Low), fills with a little bounce when ticked.
struct TodoCheckbox: View {
    let done: Bool
    let priority: Priority
    var size: CGFloat = 18
    /// What is ticked, for VoiceOver ("Complete “Buy milk”") when the checkbox stands on its own.
    var name: String? = nil
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                Circle()
                    .strokeBorder(done ? Theme.accent : ring, lineWidth: 1.5)
                    .background(Circle().fill(done ? Theme.accent : (priority.rank >= Priority.high.rank ? ring.opacity(0.10) : .clear)))
                if done {
                    Image(systemName: "checkmark")
                        .font(.system(size: size * 0.5, weight: .bold))
                        .foregroundStyle(Theme.onAccent)
                        .transition(.pop)
                }
            }
            .frame(width: size, height: size)
            .scaleEffect(done ? 1.0 : 0.96)
            .animation(Motion.or(.spring(response: 0.28, dampingFraction: 0.55)), value: done)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(done ? "Reopen" : "Complete")
        .accessibilityLabel(name.map { done ? "Reopen “\($0)”" : "Complete “\($0)”" } ?? (done ? "Reopen" : "Complete"))
    }

    private var ring: Color { priority.rank >= Priority.high.rank ? priority.tint : Theme.textMuted }
}

/// Right-click menu for a task (rows and the details panel).
struct TodoTaskMenu: View {
    let task: TaskItem
    let store: TodoStore

    var body: some View {
        Button(task.isDone ? "Reopen" : "Complete") { store.toggle(task) }
        Button("Edit Details") { store.selectedId = task.id }
        Divider()
        Menu("Priority") {
            ForEach(Priority.allCases.reversed()) { p in
                Button { store.update(task.id, ["priority": .string(p.rawValue)]) } label: {
                    if p == task.priority { Label(p.label, systemImage: "checkmark") } else { Text(p.label) }
                }
            }
        }
        Menu("Due Date") {
            Button("Today") { store.quickDue(task, days: 0) }
            Button("Tomorrow") { store.quickDue(task, days: 1) }
            Button("Next Week") {
                let wd = AppTime.calendar.component(.weekday, from: .now)  // 1 = Sunday
                store.quickDue(task, days: (9 - wd) % 7 == 0 ? 7 : (9 - wd) % 7)
            }
            if task.dueAt != nil { Divider(); Button("No Date") { store.quickDue(task, days: nil) } }
        }
        Menu("Move To") {
            Button { store.move(task, to: nil) } label: {
                if task.projectId == nil { Label("Inbox", systemImage: "checkmark") } else { Label("Inbox", systemImage: "tray") }
            }
            ForEach(store.projects) { p in
                Button { store.move(task, to: p.id) } label: {
                    if task.projectId == p.id { Label(p.name, systemImage: "checkmark") } else { Label(p.name, systemImage: p.symbol) }
                }
            }
        }
        Divider()
        Button("Duplicate") { store.duplicate(task) }
        Button("Delete", role: .destructive) { store.delete(task) }
    }
}
