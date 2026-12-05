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
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let e = timer.error { ErrorBanner(message: e) { timer.error = nil } }
                if let s = timer.session { HabitTimerBanner(session: s) }
                if habits.isEmpty {
                    EmptyState(icon: "flame", title: "No habits yet",
                               message: "Track routines like exercise, reading or sleep. Missed days are fine; streaks just start again.",
                               actionTitle: "New Habit") { sheet = .new }
                        .cardBackground()
                } else {
                    HStack(alignment: .top, spacing: Layout.gap) {
                        todayCard.frame(maxWidth: .infinity)
                        trendCard.frame(maxWidth: .infinity)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 360), spacing: Layout.gap, alignment: .top)],
                              alignment: .leading, spacing: Layout.gap) {
                        ForEach(habits) { h in
                            HabitCard(habit: h, onEdit: { sheet = .edit(h) })
                        }
                    }
                    HabitProgressChart(habits: habits)
                    HabitProgressLog(habits: habits)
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
            ProgressView(value: Double(done), total: Double(max(active.count, 1)))
            VStack(spacing: Space.sm) {
                ForEach(active) { h in HabitCheckRow(habit: h, onEdit: { sheet = .edit(h) }) }
            }
        }
    }

    private var trendCard: some View {
        Card(title: "Last 30 days", icon: "chart.xyaxis.line", fillHeight: true) {
            Chart(completion, id: \.day) { d in
                BarMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                        y: .value("Done", d.total == 0 ? 0 : Double(d.completed) / Double(d.total) * 100))
                    .foregroundStyle(Theme.success.gradient)
            }
            .chartYScale(domain: 0...100)
            .chartYAxis { AxisMarks(values: [0, 50, 100]) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)%") } }
            .frame(height: 110)
            Text("Share of daily habits completed each day").font(.caption).foregroundStyle(.secondary)
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            async let h: [Habit] = api.get("/habits", query: ["include_inactive": showInactive ? "true" : "false"])
            async let c: [DayCompletion] = api.get("/habits/completion", query: ["days": "30"])
            (habits, completion) = try await (h, c)
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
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
        Button {
            Task {
                if !mine { await timer.start(habit, api: api) }
                else if timer.session?.isRunning == true { await timer.pause(api: api) }
                else if timer.session?.status == "paused" { await timer.resume(api: api) }
                else { timer.recording = timer.session }
            }
        } label: {
            Image(systemName: !mine ? "play.circle" : timer.session?.isRunning == true ? "pause.circle.fill"
                  : timer.session?.status == "paused" ? "play.circle.fill" : "square.and.pencil")
                .foregroundStyle(mine ? Theme.accent : .secondary)
        }
        .buttonStyle(.borderless)
        .disabled(other || timer.busy)
        .help(other ? "Finish the \(timer.session?.habitName ?? "other") session first"
              : !mine ? "Start a timer for \(habit.name)"
              : timer.session?.isRunning == true ? "Pause the timer" : timer.session?.status == "paused" ? "Resume the timer"
              : "Record this session")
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

    private var done: Bool { habit.stats?.doneToday == true }

    var body: some View {
        HStack(spacing: Space.md) {
            Button(action: tap) {
                Image(systemName: done ? "checkmark.circle.fill" : "circle")
                    .font(.title3).foregroundStyle(done ? Theme.success : .secondary)
            }
            .buttonStyle(.plain)
            if let onEdit {
                Button(action: onEdit) { Text(habit.name).foregroundStyle(.primary) }
                    .buttonStyle(.plain)
                    .help("Edit this habit")
            } else {
                Text(habit.name)
            }
            Spacer(minLength: 8)
            // Fixed-width columns so every row lines up, whatever the habit.
            Text(detail).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 130, alignment: .trailing).lineLimit(1)
            Group {
                if let s = habit.stats, s.currentStreak > 0 {
                    Label("\(s.currentStreak)", systemImage: "flame.fill").font(.caption).foregroundStyle(Theme.warning)
                        .help("Current streak: \(s.currentStreak) \(s.streakUnit)")
                }
            }
            .frame(width: 44, alignment: .trailing)
            if showsTimer { HabitTimerButton(habit: habit).frame(width: 20) }
            if let onEdit {
                IconButton(icon: "pencil", help: "Edit this habit", action: onEdit)
                    .frame(width: 20)
            }
        }
        .contentShape(Rectangle())
        .contextMenu {
            if let onEdit { Button("Edit Habit…", action: onEdit) }
        }
        .popover(isPresented: $askValue) {
            HStack {
                TextField("Amount", text: $value).frame(width: 90).onSubmit(saveValue)
                Text(habit.unit ?? "")
                Button("Log", action: saveValue).keyboardShortcut(.defaultAction)
            }
            .padding()
        }
    }

    private var detail: String {
        var parts: [String] = []
        if let t = habit.targetValue { parts.append("\(fmt(habit.stats?.todayValue ?? 0)) / \(fmt(t)) \(habit.unit ?? "")") }
        if habit.frequency == "weekly", let s = habit.stats { parts.append("\(s.periodProgress)/\(habit.targetPerPeriod) this week") }
        return parts.joined(separator: " · ")
    }

    private func tap() {
        if !done && habit.targetValue != nil {
            value = habit.stats?.todayValue.map(fmt) ?? fmt(habit.targetValue!)
            askValue = true
        } else {
            Task { await set(done ? nil : HabitLogInput()) }
        }
    }

    private func saveValue() {
        askValue = false
        Task { await set(HabitLogInput(value: Double(value.replacingOccurrences(of: ",", with: ".")))) }
    }

    private func set(_ log: HabitLogInput?) async {
        guard let api else { return }
        let path = "/habits/\(habit.id)/logs/\(DayString.from(.now))"
        if let log {
            let _: HabitLog? = try? await api.put(path, log)
        } else {
            try? await api.delete(path)
        }
        events.dataChanged()
    }

    private func fmt(_ v: Double) -> String { v == v.rounded() ? String(Int(v)) : String(format: "%.1f", v) }
}

private struct HabitCard: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let habit: Habit
    var onEdit: () -> Void
    @State private var logs: [String: HabitLog] = [:]

    var body: some View {
        Card(fillHeight: true) {
            HStack(alignment: .top) {
                Button(action: onEdit) {
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(habit.name).font(.headline).foregroundStyle(.primary)
                        Text(subtitle).font(.caption).foregroundStyle(.secondary)
                    }
                }
                .buttonStyle(.plain)
                .help("Edit this habit")
                Spacer()
                if !habit.active { Text("Paused").font(.caption).foregroundStyle(.secondary) }
                if habit.active { HabitTimerButton(habit: habit) }
                IconButton(icon: "pencil", help: "Edit this habit", action: onEdit)
            }
            let st = habit.stats
            Grid(alignment: .leading, horizontalSpacing: 12) {
                GridRow {
                    metric(st.map { "\($0.currentStreak)" } ?? "–", st?.streakUnit == "weeks" ? "week streak" : "day streak")
                    metric(st.map { "\($0.longestStreak)" } ?? "–", "longest")
                    metric(st.map { "\(Int($0.completionRateWeek * 100))%" } ?? "–", "7 days")
                    metric(st.map { "\(Int($0.completionRateMonth * 100))%" } ?? "–", "30 days")
                }
            }
            if let ss = habit.sessionStats, ss.sessions > 0 {
                Label("\(ss.sessions) session\(ss.sessions == 1 ? "" : "s") · \(SessionTime.short(ss.totalSeconds))"
                      + (ss.totalProgress > 0 ? " · \(fmtAmount(ss.totalProgress)) \(habit.unit ?? "")" : "")
                      + (ss.weekSeconds > 0 ? " · \(SessionTime.short(ss.weekSeconds)) this week" : ""),
                      systemImage: "timer")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    .help("Recorded timer sessions: count, total time, total progress")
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
        if let t = habit.targetValue { parts.append("target \(Int(t)) \(habit.unit ?? "")") }
        if let c = habit.category, !c.isEmpty { parts.append(c) }
        return parts.joined(separator: " · ")
    }

    private func metric(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.title3.weight(.semibold)).monospacedDigit()
            Text(label).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func setActive(_ on: Bool) async {
        let _: Habit? = try? await api?.patch("/habits/\(habit.id)", ["active": on])
        events.dataChanged()
    }

    private func loadLogs() async {
        let start = AppTime.calendar.date(byAdding: .day, value: -7 * HabitCalendar.weeks, to: .now)!
        let list: [HabitLog] = (try? await api?.get("/habits/\(habit.id)/logs",
                                                    query: ["start": DayString.from(start)])) ?? []
        logs = Dictionary(uniqueKeysWithValues: list.map { ($0.day, $0) })
    }

    /// Clicking a past day in the calendar fixes a forgotten check-off (or removes a wrong one).
    private func toggle(_ day: String) async {
        guard let api else { return }
        let path = "/habits/\(habit.id)/logs/\(day)"
        if logs[day] != nil {
            try? await api.delete(path)
        } else {
            let _: HabitLog? = try? await api.put(path, HabitLogInput(value: habit.targetValue))
        }
        events.dataChanged()
    }
}

/// GitHub-style grid of the last few weeks. Green = done, faint = logged below target.
struct HabitCalendar: View {
    static let weeks = 12
    let logs: [String: HabitLog]
    var onToggle: (String) -> Void

    var body: some View {
        let cal = AppTime.calendar
        let today = cal.startOfDay(for: .now)
        let thisWeek = cal.dateInterval(of: .weekOfYear, for: today)!.start
        let first = cal.date(byAdding: .weekOfYear, value: -(Self.weeks - 1), to: thisWeek)!
        HStack(spacing: Space.xs) {
            ForEach(0..<Self.weeks, id: \.self) { w in
                VStack(spacing: Space.xs) {
                    ForEach(0..<7, id: \.self) { d in
                        let day = cal.date(byAdding: .day, value: w * 7 + d, to: first)!
                        let key = DayString.from(day)
                        let log = logs[key]
                        let state = log == nil ? "not logged" : log!.done ? "done" : "partly done"
                        let label = "\(AppTime.date(day, year: true, weekday: true)), \(state)"
                        let cell = RoundedRectangle(cornerRadius: Radius.xs)
                            .fill(day > today ? Color.clear : log == nil ? Color.secondary.opacity(0.15)
                                  : (log!.done ? Theme.success : Theme.success.opacity(0.35)))
                            .frame(width: 13, height: 13)
                            .overlay(cal.isDateInToday(day) ? RoundedRectangle(cornerRadius: Radius.xs).strokeBorder(.primary.opacity(0.6)) : nil)
                            .help(label)
                        if day <= today {
                            cell.pressable(label) { onToggle(key) }
                        } else {
                            cell.accessibilityHidden(true)
                        }
                    }
                }
            }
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
                Stepper("\(input.targetPerPeriod) times per week", value: $input.targetPerPeriod, in: 1...7)
            }
            Toggle("Measure an amount", isOn: $hasTarget)
            if hasTarget {
                HStack {
                    TextField("Target", text: $targetText, prompt: Text("Target, e.g. 120"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 140)
                    TextField("Unit", text: Binding($input.unit, default: ""), prompt: Text("Unit (minutes, pages…)"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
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
                    .disabled(input.name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .confirmationDialog("Delete \(habit?.name ?? "habit") and its history?", isPresented: $confirmDelete) {
            Button("Delete", role: .destructive) { Task { await delete() } }
        } message: { Text("To keep its history, turn off “Active” instead.") }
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
        targetText = h.targetValue.map { $0 == $0.rounded() ? String(Int($0)) : String($0) } ?? ""
    }

    private func save() async {
        guard let api else { return }
        var body = input
        if input.frequency == "daily" { body.targetPerPeriod = 1 }
        if hasTarget {
            guard let t = Double(targetText.replacingOccurrences(of: ",", with: ".")), t > 0 else {
                error = "Enter a target number greater than 0"; return
            }
            body.targetValue = t
        } else {
            body.targetValue = nil
            body.unit = nil
        }
        do {
            if let habit {
                let _: Habit = try await api.patch("/habits/\(habit.id)", body)
            } else {
                let _: Habit = try await api.post("/habits", body)
            }
            onSaved(); dismiss()
        } catch { self.error = error.localizedDescription }
    }

    private func delete() async {
        guard let habit else { return }
        do { try await api?.delete("/habits/\(habit.id)"); onSaved(); dismiss() } catch { self.error = error.localizedDescription }
    }
}
