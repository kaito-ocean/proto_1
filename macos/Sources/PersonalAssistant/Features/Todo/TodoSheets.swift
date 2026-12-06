import SwiftUI

/// Create or edit a project: name, icon and a palette colour.
struct ProjectEditor: View {
    let store: TodoStore
    @State var draft: ProjectDraft
    @Environment(\.dismiss) private var dismiss
    @State private var error: String?
    @State private var saving = false

    var body: some View {
        Form {
            TextField("Name", text: $draft.name, prompt: Text("e.g. University"))
            LabeledContent("Colour") {
                HStack(spacing: Space.sm) {
                    ForEach(EventColor.names.filter { $0 != "red" }, id: \.self) { name in
                        Button { draft.color = name } label: {
                            Circle().fill(EventColor.named(name)).frame(width: 18, height: 18)
                                .overlay(Circle().strokeBorder(Theme.textPrimary, lineWidth: draft.color == name ? 2 : 0)
                                    .padding(-Space.xs))
                        }
                        .buttonStyle(.press).help(name.capitalized)
                        .accessibilityLabel(name.capitalized)
                        .accessibilityAddTraits(draft.color == name ? .isSelected : [])
                    }
                }
            }
            LabeledContent("Icon") {
                LazyVGrid(columns: Array(repeating: GridItem(.fixed(28), spacing: Space.xs), count: 10), spacing: Space.xs) {
                    ForEach(ProjectIcons.all, id: \.self) { icon in
                        Button { draft.icon = icon } label: {
                            Image(systemName: icon)
                                .font(.system(size: IconSize.regular))
                                .foregroundStyle(draft.icon == icon ? Theme.onAccent : EventColor.named(draft.color))
                                .frame(width: 28, height: 28)
                                .background(draft.icon == icon ? EventColor.named(draft.color) : Theme.surfaceSecondary,
                                            in: RoundedRectangle(cornerRadius: Radius.sm, style: .continuous))
                        }
                        .buttonStyle(.press).help(ProjectIcons.name(icon))
                        .accessibilityLabel(ProjectIcons.name(icon))
                        .accessibilityAddTraits(draft.icon == icon ? .isSelected : [])
                    }
                }
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await save() } })
            }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .sheetTitle(draft.id == nil ? "New Project" : "Edit Project")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button { Task { await save() } } label: { LoadingLabel(title: draft.id == nil ? "Create" : "Save", loading: saving) }
                    .disabled(draft.name.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        if let e = await store.saveProject(id: draft.id, name: draft.name.trimmingCharacters(in: .whitespaces),
                                           icon: draft.icon, color: draft.color) {
            error = e
        } else {
            dismiss()
        }
    }
}

/// Plan My Day: today's most important tasks fitted into today's free time. Nothing changes until you
/// choose "Add to Calendar".
struct PlanDaySheet: View {
    let store: TodoStore
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    @State private var plan: DayPlan?
    @State private var picked: Set<Int> = []
    @State private var error: String?
    @State private var adding = false

    var body: some View {
        VStack(alignment: .leading, spacing: Layout.gap) {
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil },
                            onRetry: { Task { if plan == nil { await load() } else { await addToCalendar() } } })
            }
            if let plan {
                Text(plan.summary).font(.secondaryText).foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                if plan.blocks.isEmpty {
                    CardEmpty(icon: "calendar.badge.checkmark", text: "Nothing to fit in right now.")
                } else {
                    VStack(spacing: 0) {
                        ForEach(plan.blocks) { b in
                            HStack(spacing: Space.md) {
                                Toggle("Add “\(b.title)”, \(AppTime.time(b.startAt)) to \(AppTime.time(b.endAt))",
                                       isOn: Binding(get: { picked.contains(b.taskId) },
                                                     set: { if $0 { picked.insert(b.taskId) } else { picked.remove(b.taskId) } }))
                                    .toggleStyle(.checkbox).labelsHidden()
                                Text("\(AppTime.time(b.startAt))–\(AppTime.time(b.endAt))")
                                    .font(.secondaryText.monospacedDigit()).foregroundStyle(Theme.textSecondary)
                                    .frame(width: 130, alignment: .leading)
                                RoundedRectangle(cornerRadius: Radius.xs, style: .continuous)
                                    .fill(EventColor.series(plan.blocks.firstIndex(of: b) ?? 0))
                                    .frame(width: 4, height: 24)
                                    .accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: Space.xxs) {
                                    Text(b.title).font(.rowTitle).lineLimit(1).help(b.title)
                                    Text(DurationText.text(seconds: b.minutes * 60) + (b.estimated ? "" : " (default — no estimate set)"))
                                        .font(.captionText).foregroundStyle(Theme.textSecondary)
                                }
                                Spacer()
                                if b.priority.rank >= Priority.high.rank { PriorityBadge(priority: b.priority) }
                            }
                            .padding(.vertical, Space.sm)
                            if b.id != plan.blocks.last?.id { Rectangle().fill(Theme.line).frame(height: 1) }
                        }
                    }
                    .padding(.horizontal, Layout.cardPadding)
                    .cardBackground()
                }
                if !plan.skipped.isEmpty {
                    Banner(message: "Didn’t fit today: " + plan.skipped.map(\.title).formatted(.list(type: .and)),
                           icon: "exclamationmark.triangle.fill", color: Theme.warning)
                }
                Text("Suggestions only. Adding them creates calendar blocks linked to the tasks; due dates don’t change.")
                    .font(.captionText).foregroundStyle(Theme.textMuted).fixedSize(horizontal: false, vertical: true)
            } else if error == nil {
                LoadingState(text: "Looking at your free time…")
            }
        }
        .padding(Layout.page)
        .frame(width: SheetWidth.wide)
        .sheetTitle("Plan My Day")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button { Task { await addToCalendar() } } label: {
                    LoadingLabel(title: "Add \(picked.count) to Calendar", loading: adding)
                }
                .disabled(picked.isEmpty || adding)
            }
        }
        .task { await load() }
    }

    private func load() async {
        guard let api = store.api else { return }
        error = nil
        do {
            let p: DayPlan = try await api.get("/tasks/plan-day")
            plan = p
            picked = Set(p.blocks.map(\.taskId))
        } catch {
            self.error = "Couldn’t plan your day. Check that the local AI is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func addToCalendar() async {
        guard let api = store.api, let plan else { return }
        adding = true
        defer { adding = false }
        let iso = ISO8601DateFormatter()
        var added = 0
        do {
            for b in plan.blocks where picked.contains(b.taskId) {
                let body: [String: JSONValue] = ["title": .string(b.title), "start_at": .string(iso.string(from: b.startAt)),
                                                 "end_at": .string(iso.string(from: b.endAt)), "task_id": .int(b.taskId),
                                                 "category": .string("task")]
                let _: JSONValue = try await api.post("/events", JSONValue.object(body))
                picked.remove(b.taskId)  // added: Try Again only adds the rest, never a block twice
                added += 1
            }
            events.dataChanged()
            store.toast = UndoToastData(message: String(AttributedString(localized: "Added ^[\(added) block](inflect: true) to your calendar").characters),
                                        icon: "calendar.badge.plus", undo: nil)
            dismiss()
        } catch {
            if added > 0 { events.dataChanged() }
            let done = added > 0 ? String(AttributedString(localized: "Added ^[\(added) block](inflect: true); ").characters) : ""
            self.error = "\(done)Couldn’t add the rest to your calendar. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
