import Charts
import SwiftUI

struct HabitsView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Environment(HabitTimerStore.self) private var timer

    @State private var habits: [Habit] = []
    @State private var completion: [DayCompletion] = []
    @State private var showInactive = false
    @State private var sheet: HabitSheet?
    @State private var loaded = false
    @State private var error: String?

    var body: some View {
        VStack(spacing: 0) {
            PageActions {
                Toggle("Show paused habits", isOn: $showInactive).toggleStyle(.switch).controlSize(.small)
            } trailing: {
                Button { sheet = .new } label: { Label("New Habit", systemImage: "plus") }.primaryAction()
            }
            .pageWidth()
            PageScroll {
                if let e = timer.error {
                    ErrorBanner(message: e, onDismiss: { timer.error = nil },
                                onRetry: timer.canRetry ? { Task { await timer.retry(api: api) } } : nil)
                }
                if let s = timer.session { HabitTimerBanner(session: s) }
                if !loaded {
                    // Nothing loaded yet: never claim "No habits yet" before we know.
                    Card {
                        if let error {
                            EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your habits",
                                       message: error, actionTitle: "Try Again") { Task { await load() } }
                        } else {
                            LoadingState(text: "Loading habits…")
                        }
                    }
                } else {
                    if let error {
                        ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    }
                    if habits.isEmpty {
                        EmptyState(icon: "flame", title: "No habits yet",
                                   message: "Track routines like exercise, reading or sleep. Missed days are fine; streaks just start again.",
                                   actionTitle: "New Habit") { sheet = .new }
                            .cardBackground()
                    } else {
                        AdaptiveColumns(minColumnWidth: 300) {
                            todayCard
                            trendCard
                        }
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 360), spacing: Layout.gap, alignment: .top)],
                                  alignment: .leading, spacing: Layout.gap) {
                            ForEach(habits) { h in
                                HabitCard(habit: h, onEdit: { sheet = .edit(h) }) { self.error = $0 }
                            }
                        }
                        HabitProgressChart(habits: habits)
                        HabitProgressLog(habits: habits)
                    }
                }
            }
        }
        .navigationTitle("Habits")
        .task(id: "\(showInactive)|\(events.dataVersion)") { await load() }
        .task(id: events.dataVersion) { await timer.refresh(api) }
        .sheet(item: $sheet) { s in
            switch s {
            case .new: HabitEditor(habit: nil) { events.dataChanged() }
            case .edit(let h): HabitEditor(habit: h) { events.dataChanged() }
            }
        }
    }

    private var active: [Habit] { habits.filter(\.active) }

    private var todayCard: some View {
        let done = active.filter { $0.stats?.doneToday == true }.count
        return Card(title: "Today · \(done) of \(active.count) done", icon: "checklist", fillHeight: true) {
            if active.isEmpty {
                CardEmpty(icon: "pause.circle", text: "All habits are paused.")
            } else {
                ProgressView(value: Double(done), total: Double(max(active.count, 1)))
                    .accessibilityLabel("Habits done today")
                    .accessibilityValue("\(done) of \(active.count)")
                VStack(spacing: Space.sm) {
                    ForEach(active) { h in HabitCheckRow(habit: h, onEdit: { sheet = .edit(h) }) }
                }
            }
        }
    }

    private var trendCard: some View {
        Card(title: "Last 30 days", icon: "chart.xyaxis.line", fillHeight: true) {
            Chart(completion, id: \.day) { d in
                BarMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                        y: .value("Done", d.total == 0 ? 0 : Double(d.completed) / Double(d.total) * 100))
                    .foregroundStyle(by: .value("Series", "Done"))
            }
            .chartForegroundStyleScale(["Done": EventColor.green])
            .chartLegend(.hidden)
            .chartYScale(domain: 0...100)
            .chartYAxis { AxisMarks(values: [0, 50, 100]) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)%") } }
            .frame(height: 110)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Daily habits completed, last 30 days")
            .accessibilityValue(trendSummary)
            Text("Share of daily habits completed each day").font(.captionText).foregroundStyle(.secondary)
        }
    }

    /// What the bar chart shows, in words, for VoiceOver.
    private var trendSummary: String {
        let days = completion.filter { $0.total > 0 }
        guard !days.isEmpty else { return "No habits logged yet" }
        let done = days.reduce(0) { $0 + $1.completed }, total = days.reduce(0) { $0 + $1.total }
        let full = days.filter { $0.completed == $0.total }.count
        return "\(done) of \(total) check-ins done; every habit done on \(full) of \(days.count) days"
    }

    private func load() async {
        guard let api else { return }
        do {
            async let h: [Habit] = api.get("/habits", query: ["include_inactive": showInactive ? "true" : "false"])
            async let c: [DayCompletion] = api.get("/habits/completion", query: ["days": "30"])
            (habits, completion) = try await (h, c)
            error = nil
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your habits; showing what loaded earlier. Try again in a moment. (\(error.localizedDescription))"
                : "Check that sudoAI’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }
}

/// ▶ for a habit: starts its timer. While its session is open it shows the state instead; other habits'
/// buttons are disabled, since only one session runs at a time.
struct HabitTimerButton: View {
    @Environment(\.api) private var api
    @Environment(HabitTimerStore.self) private var timer
    let habit: Habit

    var body: some View {
        let mine = timer.session?.habitId == habit.id
        let other = timer.session != nil && !mine
        IconButton(icon: !mine ? "play.circle" : timer.session?.isRunning == true ? "pause.circle.fill"
                   : timer.session?.status == "paused" ? "play.circle.fill" : "square.and.pencil",
                   help: other ? "Start a timer for \(habit.name) (finish the \(timer.session?.habitName ?? "other") session first)"
                   : !mine ? "Start a timer for \(habit.name)"
                   : timer.session?.isRunning == true ? "Pause the timer" : timer.session?.status == "paused" ? "Resume the timer"
                   : "Record this session",
                   tint: mine ? Theme.accent : nil) {
            Task {
                if !mine { await timer.start(habit, api: api) }
                else if timer.session?.isRunning == true { await timer.pause(api: api) }
                else if timer.session?.status == "paused" { await timer.resume(api: api) }
                else { timer.recording = timer.session }
            }
        }
        .disabled(other || timer.busy)
    }
}

/// Which habit form is open (one sheet for both, so it always opens reliably).
enum HabitSheet: Identifiable {
    case new
    case edit(Habit)
    var id: String { if case .edit(let h) = self { "edit-\(h.id)" } else { "new" } }
}

/// Check off a habit for today. Habits with a numeric target ask for the amount.
/// Click the habit's name (or right-click → Edit) to change it.
struct HabitCheckRow: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let habit: Habit
    var onEdit: (() -> Void)? = nil
    var showsTimer = true
    @State private var askValue = false
    @State private var value = ""
    @State private var failed: Change?
    @State private var error: String?

    private enum Change { case log(HabitLogInput), remove }

    private var done: Bool { habit.stats?.doneToday == true }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            row
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; failed = nil },
                            onRetry: failed.map { change in { Task { await set(change) } } })
            }
        }
    }

    private var row: some View {
        HStack(spacing: Space.md) {
            Button(action: tap) {
                Image(systemName: done ? "checkmark.circle.fill" : "circle")
                    .font(.title3).foregroundStyle(done ? Theme.success : .secondary)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(done ? "Uncheck \(habit.name)" : "Check off \(habit.name)")
            .accessibilityValue(done ? "done today" : "not done today")
            if let onEdit {
                Button(action: onEdit) { Text(habit.name).foregroundStyle(.primary) }
                    .buttonStyle(.plain)
                    .accessibilityHint("Edits the habit")
            } else {
                Text(habit.name)
            }
            Spacer(minLength: Space.sm)
            // Fixed-width columns so every row lines up, whatever the habit.
            Text(detail).font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 130, alignment: .trailing).lineLimit(1)
                .help(detail)  // the column can cut a long amount short
            Group {
                if let s = habit.stats, s.currentStreak > 0 {
                    Label("\(s.currentStreak)", systemImage: "flame.fill").font(.captionText.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .accessibilityLabel(streakText(s))
                }
            }
            .frame(width: 44, alignment: .trailing)
            if showsTimer { HabitTimerButton(habit: habit).frame(width: IconSize.button) }
            if let onEdit {
                IconButton(icon: "pencil", help: "Edit \(habit.name)", action: onEdit)
            }
        }
        .contentShape(Rectangle())
        .contextMenu {
            if let onEdit { Button("Edit Habit…", action: onEdit) }
        }
        .popover(isPresented: $askValue) {
            Card(plain: true) {
                HStack(spacing: Space.sm) {
                    TextField("Amount", text: $value, prompt: Text("e.g. \(fmtAmount(habit.targetValue ?? 1))"))
                        .frame(width: 90).onSubmit(saveValue)
                    if let unit = habit.unit, !unit.isEmpty { Text(unit).foregroundStyle(.secondary) }
                    Button("Log", action: saveValue).keyboardShortcut(.defaultAction)
                }
            }
        }
    }

    private func streakText(_ s: HabitStats) -> String {
        s.streakUnit == "weeks" ? String(localized: "Current streak: ^[\(s.currentStreak) week](inflect: true)")
                                : String(localized: "Current streak: ^[\(s.currentStreak) day](inflect: true)")
    }

    private var detail: String {
        var parts: [String] = []
        if let t = habit.targetValue {
            parts.append("\(fmtAmount(habit.stats?.todayValue ?? 0)) / \(fmtAmount(t)) \(habit.unit ?? "")"
                .trimmingCharacters(in: .whitespaces))
        }
        if habit.frequency == "weekly", let s = habit.stats { parts.append("\(s.periodProgress)/\(habit.targetPerPeriod) this week") }
        return parts.joined(separator: " · ")
    }

    private func tap() {
        if !done, let target = habit.targetValue {
            value = fmtAmount(habit.stats?.todayValue ?? target)
            askValue = true
        } else {
            Task { await set(done ? .remove : .log(HabitLogInput())) }
        }
    }

    private func saveValue() {
        askValue = false
        Task { await set(.log(HabitLogInput(value: Double(value.replacingOccurrences(of: ",", with: "."))))) }
    }

    private func set(_ change: Change) async {
        guard let api else { return }
        let path = "/habits/\(habit.id)/logs/\(DayString.from(.now))"
        do {
            switch change {
            case .log(let log): let _: HabitLog? = try await api.put(path, log)
            case .remove: try await api.delete(path)
            }
            failed = nil
            error = nil
        } catch is CancellationError {
            return
        } catch {
            failed = change
            let verb = if case .remove = change { "uncheck" } else { "check off" }
            self.error = "Couldn’t \(verb) “\(habit.name)”. Try again in a moment. (\(error.localizedDescription))"
            return
        }
        events.dataChanged()
    }
}

private struct HabitCard: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let habit: Habit
    var onEdit: () -> Void
    var onError: (String) -> Void
    @State private var logs: [String: HabitLog] = [:]

    var body: some View {
        Card(fillHeight: true) {
            HStack(alignment: .top) {
                Button(action: onEdit) {
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(habit.name).font(.cardTitle).foregroundStyle(.primary)
                        Text(subtitle).font(.captionText).foregroundStyle(.secondary)
                    }
                }
                .buttonStyle(.plain)
                .accessibilityHint("Edits the habit")
                Spacer()
                if !habit.active { StatusBadge(text: "Paused", icon: "pause.fill") }
                if habit.active { HabitTimerButton(habit: habit) }
                IconButton(icon: "pencil", help: "Edit \(habit.name)", action: onEdit)
            }
            let st = habit.stats
            Grid(alignment: .leading, horizontalSpacing: Space.md) {
                GridRow {
                    metric(st.map { "\($0.currentStreak)" } ?? "–", st?.streakUnit == "weeks" ? "week streak" : "day streak")
                    metric(st.map { "\($0.longestStreak)" } ?? "–", "longest")
                    metric(st.map { "\(Int($0.completionRateWeek * 100))%" } ?? "–", "7 days")
                    metric(st.map { "\(Int($0.completionRateMonth * 100))%" } ?? "–", "30 days")
                }
            }
            if let ss = habit.sessionStats, ss.sessions > 0 {
                let text = String(localized: "^[\(ss.sessions) session](inflect: true) · \(SessionTime.short(ss.totalSeconds))")
                    + (ss.totalProgress > 0 ? " · \(fmtAmount(ss.totalProgress)) \(habit.unit ?? "")" : "")
                    + (ss.weekSeconds > 0 ? " · \(SessionTime.short(ss.weekSeconds)) this week" : "")
                Label(text, systemImage: "timer")
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(1)
                    .help(text)  // the line can be cut short in a narrow card
            }
            Spacer(minLength: 0)
            HabitCalendar(logs: logs) { day in Task { await toggle(day) } }
                .frame(maxWidth: .infinity)
        }
        .contextMenu {
            Button("Edit Habit…", action: onEdit)
            Button(habit.active ? "Pause Habit" : "Resume Habit") { Task { await setActive(!habit.active) } }
        }
        .task(id: events.dataVersion) { await loadLogs() }
    }

    private var subtitle: String {
        var parts = [habit.frequency == "weekly" ? "\(habit.targetPerPeriod)× per week" : "Daily"]
        if let t = habit.targetValue { parts.append("target \(fmtAmount(t)) \(habit.unit ?? "")".trimmingCharacters(in: .whitespaces)) }
        if let c = habit.category, !c.isEmpty { parts.append(c) }
        return parts.joined(separator: " · ")
    }

    private func metric(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(value).font(.metricSmall)
            Text(label).font(.smallText).foregroundStyle(.secondary).lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private func setActive(_ on: Bool) async {
        guard let api else { return }
        do {
            let _: Habit = try await api.patch("/habits/\(habit.id)", ["active": on])
            events.dataChanged()
        } catch {
            onError("Couldn’t \(on ? "resume" : "pause") “\(habit.name)”. Try again in a moment. (\(error.localizedDescription))")
        }
    }

    private func loadLogs() async {
        guard let api else { return }
        let start = AppTime.calendar.date(byAdding: .day, value: -7 * HabitCalendar.weeks, to: .now)!
        do {
            let list: [HabitLog] = try await api.get("/habits/\(habit.id)/logs", query: ["start": DayString.from(start)])
            logs = Dictionary(list.map { ($0.day, $0) }, uniquingKeysWith: { a, _ in a })
        } catch is CancellationError {
        } catch {
            onError("Couldn’t load the history of “\(habit.name)”. Try again in a moment. (\(error.localizedDescription))")
        }
    }

    /// Clicking a past day in the calendar fixes a forgotten check-off (or removes a wrong one).
    private func toggle(_ day: String) async {
        guard let api else { return }
        let path = "/habits/\(habit.id)/logs/\(day)"
        do {
            if logs[day] != nil {
                try await api.delete(path)
            } else {
                let _: HabitLog? = try await api.put(path, HabitLogInput(value: habit.targetValue))
            }
            events.dataChanged()
        } catch {
            onError("Couldn’t change that day for “\(habit.name)”. Try again in a moment. (\(error.localizedDescription))")
        }
    }
}

/// GitHub-style grid of the last few weeks. Each state has its own shape, not only its own colour:
/// ✓ done, half-filled = logged below target, empty = not logged. Today is labelled for VoiceOver.
struct HabitCalendar: View {
    static let weeks = 12
    let logs: [String: HabitLog]
    var onToggle: (String) -> Void

    var body: some View {
        let cal = AppTime.calendar
        let today = cal.startOfDay(for: .now)
        let thisWeek = cal.dateInterval(of: .weekOfYear, for: today)!.start
        let first = cal.date(byAdding: .weekOfYear, value: -(Self.weeks - 1), to: thisWeek)!
        VStack(alignment: .leading, spacing: Space.xs) {
            HStack(spacing: Space.xs) {
                ForEach(0..<Self.weeks, id: \.self) { w in
                    VStack(spacing: Space.xs) {
                        ForEach(0..<7, id: \.self) { d in
                            let day = cal.date(byAdding: .day, value: w * 7 + d, to: first)!
                            dayCell(day, today: today, isToday: cal.isDateInToday(day))
                        }
                    }
                }
            }
            Text("✓ done · ◧ below target · □ not logged. Click a day to change it.")
                .font(.smallText).foregroundStyle(Theme.textMuted)
                .accessibilityHidden(true)  // each day already says its state
        }
    }

    @ViewBuilder private func dayCell(_ day: Date, today: Date, isToday: Bool) -> some View {
        let key = DayString.from(day)
        let log = logs[key]
        let state = log == nil ? "not logged" : log!.done ? "done" : "below target"
        let label = "\(isToday ? "Today, " : "")\(AppTime.date(day, year: true, weekday: true)), \(state)"
        let symbol = log == nil ? "square" : log!.done ? "checkmark.square.fill" : "square.lefthalf.filled"
        let cell = Image(systemName: symbol)
            .font(.system(size: IconSize.small + 2))
            .foregroundStyle(log != nil ? Theme.success : isToday ? Theme.textSecondary : Theme.textMuted)
            .frame(width: 13, height: 13)
        if day > today {
            Color.clear.frame(width: 13, height: 13).accessibilityHidden(true)
        } else {
            cell.help(label)
                .pressable(label) { onToggle(key) }
                .accessibilityHint(log == nil ? "Marks the day done" : "Removes the check-off")
        }
    }
}

struct HabitEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let habit: Habit?
    var onSaved: () -> Void

    @State private var input = HabitInput(name: "")
    @State private var hasTarget = false
    @State private var targetText = ""
    @State private var confirmDelete = false
    @State private var saving = false
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Name", text: $input.name, prompt: Text("e.g. Exercise, Read 30 minutes"))
            TextField("Description", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical).lineLimit(1...4)
            TextField("Category", text: Binding($input.category, default: ""), prompt: Text("e.g. health, study"))
            Picker("Frequency", selection: $input.frequency) {
                Text("Daily").tag("daily")
                Text("Weekly").tag("weekly")
            }
            if input.frequency == "weekly" {
                Stepper("^[\(input.targetPerPeriod) time](inflect: true) per week", value: $input.targetPerPeriod, in: 1...7)
            }
            Toggle("Measure an amount", isOn: $hasTarget)
            if hasTarget {
                LabeledContent("Target") {
                    HStack {
                        TextField("Target", text: $targetText, prompt: Text("e.g. 120"))
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 140)
                        TextField("Unit", text: Binding($input.unit, default: ""), prompt: Text("e.g. minutes, pages"))
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                    }
                }
            }
            if habit != nil { Toggle("Active", isOn: $input.active) }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(habit == nil ? "New Habit" : "Edit Habit")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if habit != nil {
                ToolbarItem(placement: .destructiveAction) { Button("Delete…", role: .destructive) { confirmDelete = true } }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(habit == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.name.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
        .confirmationDialog("Delete “\(habit?.name ?? "habit")” and its history?", isPresented: $confirmDelete) {
            Button("Delete Habit", role: .destructive) { Task { await delete() } }
        } message: { Text("This can’t be undone. To keep its history, turn off “Active” instead.") }
        .onAppear { if let habit { fill(habit) } }
        .task {
            // Use the saved habit (the Dashboard only has a summary), so saving never blanks other fields.
            guard let habit, let api, let full: Habit = try? await api.get("/habits/\(habit.id)") else { return }
            fill(full)
        }
    }

    private func fill(_ h: Habit) {
        input = HabitInput(name: h.name, description: h.description, category: h.category, frequency: h.frequency,
                           targetPerPeriod: h.targetPerPeriod, targetValue: h.targetValue, unit: h.unit, active: h.active)
        hasTarget = h.targetValue != nil
        targetText = h.targetValue.map(fmtAmount) ?? ""
    }

    private func save() async {
        guard let api else { return }
        var body = input
        if input.frequency == "daily" { body.targetPerPeriod = 1 }
        if hasTarget {
            guard let t = Double(targetText.replacingOccurrences(of: ",", with: ".")), t > 0 else {
                error = "Enter a target greater than 0, such as 30."; return
            }
            body.targetValue = t
        } else {
            body.targetValue = nil
            body.unit = nil
        }
        saving = true
        defer { saving = false }
        do {
            if let habit {
                let _: Habit = try await api.patch("/habits/\(habit.id)", body)
            } else {
                let _: Habit = try await api.post("/habits", body)
            }
            onSaved(); dismiss()
        } catch {
            self.error = "Couldn’t save the habit. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete() async {
        guard let api, let habit else { return }
        do { try await api.delete("/habits/\(habit.id)"); onSaved(); dismiss() }
        catch { self.error = "Couldn’t delete the habit. Try again in a moment. (\(error.localizedDescription))" }
    }
}
