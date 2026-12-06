import SwiftUI

struct GoalsView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var goals: [Goal] = []
    @State private var editing: Goal?
    @State private var creating = false
    @State private var deleting: Goal?
    @State private var showCompleted = false
    @State private var loaded = false
    @State private var error: String?
    @State private var retry: (() -> Void)?  // what the error banner's Try Again runs

    var body: some View {
        VStack(spacing: 0) {
            PageActions {
                Text(goals.isEmpty ? "Longer-term goals with a target date" : "\(goals.filter { !$0.completed }.count) in progress")
                    .font(.secondaryText).foregroundStyle(.secondary)
            } trailing: {
                Button { creating = true } label: { Label("New Goal", systemImage: "plus") }.primaryAction()
            }
            .pageWidth()
            PageScroll {
                let active = goals.filter { !$0.completed }
                if !loaded {
                    // Nothing loaded yet: never claim "No goals yet" before we know.
                    Card {
                        if let error {
                            EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your goals",
                                       message: error, actionTitle: "Try Again") { Task { await load() } }
                        } else {
                            LoadingState(text: "Loading goals…")
                        }
                    }
                } else {
                    if !goals.isEmpty { summary }
                    if let error {
                        ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry.map { r in { r() } })
                    }
                    if goals.isEmpty {
                        EmptyState(icon: "target", title: "No goals yet",
                                   message: "Write down longer-term goals, set a target date, and track how far along you are.",
                                   actionTitle: "New Goal") { creating = true }
                            .cardBackground()
                    } else if active.isEmpty {
                        EmptyState(icon: "checkmark.seal", title: "All goals reached",
                                   message: "Add a new goal when you’re ready.", actionTitle: "New Goal") { creating = true }
                            .cardBackground()
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 340), spacing: Layout.gap, alignment: .top)],
                                  alignment: .leading, spacing: Layout.gap) {
                            ForEach(active) { g in
                                GoalCard(goal: g, onEdit: { editing = g }, onDelete: { deleting = g }) { message, again in
                                    self.error = message
                                    retry = again
                                }
                            }
                        }
                    }
                    let done = goals.filter(\.completed)
                    if !done.isEmpty {
                        Card {
                            DisclosureGroup(isExpanded: $showCompleted) {
                                VStack(spacing: 0) {
                                    ForEach(done) { g in
                                        HStack {
                                            Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.success)
                                                .accessibilityHidden(true)
                                            Text(g.title).foregroundStyle(.secondary)
                                                .accessibilityLabel("\(g.title), completed")
                                            Spacer()
                                            IconButton(icon: "pencil", help: "Edit “\(g.title)”") { editing = g }
                                        }
                                        .padding(.vertical, Space.sm)
                                        .contextMenu { Button("Delete…", role: .destructive) { deleting = g } }
                                        if g.id != done.last?.id { Divider() }
                                    }
                                }
                                .padding(.top, Space.sm)
                            } label: {
                                Text("Completed · \(done.count)").font(.cardTitle)
                            }
                        }
                    }
                }
            }
        }
        .navigationTitle("Goals")
        .task(id: events.dataVersion) { await load() }
        .sheet(isPresented: $creating) { GoalEditor(goal: nil) { events.dataChanged() } }
        .sheet(item: $editing) { GoalEditor(goal: $0) { events.dataChanged() } }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }) { g in Task { await delete(g) } }
    }

    private func load() async {
        guard let api else { return }
        do {
            goals = try await api.get("/goals")
            error = nil
            retry = nil
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your goals; showing what loaded earlier. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func delete(_ g: Goal) async {
        do {
            try await api?.delete("/goals/\(g.id)")
            events.dataChanged()
        } catch {
            self.error = "Couldn’t delete “\(g.title)”. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await delete(g) } }
        }
    }

    private var summary: some View {
        let active = goals.filter { !$0.completed }
        let behind = active.filter { [.behind, .overdue].contains($0.pace) }.count
        return StatRow {
            StatTile(value: "\(active.count)", label: "In progress", icon: "target")
            StatTile(value: "\(active.count - behind)", label: "On schedule", icon: "checkmark.circle", color: Theme.success)
            StatTile(value: "\(behind)", label: "Behind", icon: "exclamationmark.triangle", color: Theme.warning,
                     valueColor: behind > 0 ? Theme.warning : nil)
            StatTile(value: "\(goals.count - active.count)", label: "Completed", icon: "checkmark.seal", color: Theme.success)
        }
    }
}

private struct GoalCard: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let goal: Goal
    var onEdit: () -> Void
    var onDelete: () -> Void
    var onError: (_ message: String, _ retry: @escaping () -> Void) -> Void
    @State private var progress: Double = 0

    var body: some View {
        Card(fillHeight: true) {
            HStack(alignment: .top, spacing: Space.lg) {
                ZStack {
                    Circle().stroke(paceColor.opacity(0.18), lineWidth: 6)
                    Circle().trim(from: 0, to: max(0.001, progress))
                        .stroke(paceColor, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                    Text("\(Int(progress * 100))%").font(.metricSmall)
                }
                .frame(width: 58, height: 58)
                .accessibilityHidden(true)  // the progress slider below says the same
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(goal.title).font(.cardTitle).lineLimit(2).help(goal.title)
                    HStack(spacing: Space.sm) {
                        StatusBadge(text: paceLabel, color: paceColor)
                        if let due = dueText { Text(due).font(.captionText).foregroundStyle(.secondary) }
                    }
                    if let d = goal.description, !d.isEmpty {
                        Text(d).font(.secondaryText).foregroundStyle(.secondary).lineLimit(3).help(d)
                    }
                }
                Spacer(minLength: 0)
                Menu {
                    Button("Edit…", action: onEdit)
                    Button("Mark Complete") { Task { await patch(GoalPatch(completed: true)) } }
                    Divider()
                    Button("Delete…", role: .destructive, action: onDelete)
                } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .help("Actions for “\(goal.title)”").accessibilityLabel("Actions for \(goal.title)")
            }
            Spacer(minLength: 0)
            HStack(spacing: Space.sm) {
                Text("Progress").font(.captionText).foregroundStyle(.secondary).accessibilityHidden(true)
                Slider(value: $progress, in: 0...1, step: 0.05) { editing in
                    if !editing { Task { await patch(GoalPatch(progress: progress)) } }
                }
                .tint(paceColor)
                .accessibilityLabel("Progress for \(goal.title)")
                .accessibilityValue("\(Int((progress * 100).rounded())) percent")
                // VoiceOver's increment/decrement doesn't end a drag, so save those steps here.
                .accessibilityAdjustableAction { direction in
                    let step = direction == .increment ? 0.05 : direction == .decrement ? -0.05 : 0
                    progress = min(1, max(0, ((progress + step) * 20).rounded() / 20))
                    Task { await patch(GoalPatch(progress: progress)) }
                }
            }
        }
        .onAppear { progress = goal.progress }
        .onChange(of: goal.progress) { progress = goal.progress }
    }

    private var dueText: String? {
        guard let d = goal.targetDate.flatMap(DayString.date) else { return nil }
        let days = AppTime.calendar.dateComponents([.day], from: AppTime.calendar.startOfDay(for: .now), to: d).day ?? 0
        let date = AppTime.date(d, year: true)
        if days < 0 { return String(AttributedString(localized: "^[\(-days) day](inflect: true) past \(date)").characters) }
        if days == 0 { return "Due today" }
        return String(AttributedString(localized: "^[\(days) day](inflect: true) left · \(date)").characters)
    }

    private var paceLabel: String {
        switch goal.pace {
        case .done: "Done"
        case .noDeadline: "No deadline"
        case .ahead: "Ahead"
        case .onTrack: "On track"
        case .behind: "Behind"
        case .overdue: "Past target date"
        }
    }

    private var paceColor: Color {
        switch goal.pace {
        case .done, .ahead: Theme.success
        case .onTrack, .noDeadline: Theme.accent
        case .behind: Theme.warning
        case .overdue: Theme.danger
        }
    }

    private struct GoalPatch: Encodable { var progress: Double? = nil; var completed: Bool? = nil }

    private func patch(_ body: GoalPatch) async {
        guard let api else { return }
        do {
            let _: Goal = try await api.patch("/goals/\(goal.id)", body)
            events.dataChanged()
        } catch {
            let what = body.completed == true ? "mark “\(goal.title)” complete" : "save the progress of “\(goal.title)”"
            onError("Couldn’t \(what). Try again in a moment. (\(error.localizedDescription))") {
                Task { await patch(body) }
            }
            if body.progress != nil { progress = goal.progress }  // show what's actually saved
        }
    }
}

struct GoalEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let goal: Goal?
    var onSaved: () -> Void

    @State private var input = GoalInput(title: "")
    @State private var hasDate = false
    @State private var date = AppTime.calendar.date(byAdding: .month, value: 3, to: .now)!
    @State private var error: String?
    @State private var saving = false
    @State private var confirmDelete = false

    var body: some View {
        Form {
            TextField("Goal", text: $input.title, prompt: Text("e.g. Finish CFA Level 1"))
            TextField("Notes", text: Binding($input.description, default: ""), prompt: Text("Why it matters, how you’ll get there"), axis: .vertical)
                .lineLimit(2...6)
            Toggle("Target date", isOn: $hasDate)
            if hasDate { DatePicker("By", selection: $date, displayedComponents: .date) }
            LabeledContent("Progress") {
                Slider(value: $input.progress, in: 0...1, step: 0.05)
                    .accessibilityLabel("Progress")
                    .accessibilityValue("\(Int((input.progress * 100).rounded())) percent")
                Text("\(Int(input.progress * 100))%").monospacedDigit().accessibilityHidden(true)
            }
            if goal != nil {
                Toggle("Completed", isOn: Binding(get: { input.completed }, set: { on in
                    input.completed = on
                    if on { input.progress = 1 } else if input.progress >= 1 { input.progress = 0.9 }
                }))
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(goal == nil ? "New Goal" : "Edit Goal")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if goal != nil {
                ToolbarItem(placement: .destructiveAction) {
                    Button("Delete…", role: .destructive) { confirmDelete = true }
                }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(goal == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
        .confirmationDialog("Delete “\(goal?.title ?? "")”?", isPresented: $confirmDelete) {
            Button("Delete Goal", role: .destructive) { Task { await delete() } }
        } message: { Text("This can’t be undone.") }
        .onAppear {
            guard let g = goal else { return }
            input = GoalInput(title: g.title, description: g.description, targetDate: g.targetDate, progress: g.progress,
                              completed: g.completed)
            if let d = g.targetDate.flatMap(DayString.date) { hasDate = true; date = d }
        }
    }

    private func delete() async {
        guard let api, let goal else { return }
        do { try await api.delete("/goals/\(goal.id)"); onSaved(); dismiss() }
        catch { self.error = "Couldn’t delete the goal. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        var body = input
        body.targetDate = hasDate ? DayString.from(date) : nil
        if body.description?.isEmpty == true { body.description = nil }
        do {
            if let goal {
                let _: Goal = try await api.patch("/goals/\(goal.id)", body)
            } else {
                let _: Goal = try await api.post("/goals", body)
            }
            onSaved(); dismiss()
        } catch { self.error = "Couldn’t save the goal. Try again in a moment. (\(error.localizedDescription))" }
    }
}
