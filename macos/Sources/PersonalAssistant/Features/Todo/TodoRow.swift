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
            VStack(alignment: .leading, spacing: 3) {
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
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .onTapGesture { store.selectedId = selected ? nil : task.id; store.detached = nil }
        .opacity(store.justCompleted.contains(task.id) && !task.isDone ? 0.7 : 1)
        .contextMenu { TodoTaskMenu(task: task, store: store) }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityAction(named: ticked ? "Reopen" : "Complete") { store.toggle(task) }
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
                        .transition(.scale.combined(with: .opacity))
                }
            }
            .frame(width: size, height: size)
            .scaleEffect(done ? 1.0 : 0.96)
            .animation(.spring(response: 0.28, dampingFraction: 0.55), value: done)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .help(done ? "Reopen" : "Complete")
        .accessibilityLabel(done ? "Reopen" : "Complete")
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
