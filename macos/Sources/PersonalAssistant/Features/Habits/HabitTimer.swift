import Charts
import SwiftUI

/// The one open habit session (running, paused, or stopped and waiting to be recorded), shared by every
/// screen. The backend keeps the timestamps, so the clock is right after leaving the page, quitting the app
/// or restarting; this store only mirrors it and ticks the label locally.
@MainActor
@Observable
final class HabitTimerStore {
    private(set) var session: HabitSession?
    /// The session whose "Record progress" sheet is open (shown from RootView, so Stop works from any screen).
    var recording: HabitSession?
    var error: String?
    private(set) var busy = false

    func refresh(_ api: APIClient?) async {
        guard let api, let r: ActiveHabitSession = try? await api.get("/habit-sessions/active") else { return }
        session = r.session
    }

    func start(_ habit: Habit, api: APIClient?) async {
        await run(api) { api in
            let s: HabitSession = try await api.post("/habits/\(habit.id)/sessions", [String: String]())
            self.session = s
        }
    }

    func pause(api: APIClient?) async { await act("pause", api) }
    func resume(api: APIClient?) async { await act("resume", api) }

    /// Stop the clock and open the recording sheet.
    func stop(api: APIClient?) async {
        await act("stop", api)
        if let s = session, s.status == "stopped" { recording = s }
    }

    func discard(api: APIClient?, events: DataEvents) async {
        guard let s = session else { return }
        await run(api) { api in
            try await api.delete("/habit-sessions/\(s.id)")
            self.session = nil
            self.recording = nil
        }
        events.dataChanged()
    }

    /// After saving the record (or deleting a log entry): the open session is gone.
    func finished(_ id: Int) {
        if session?.id == id { session = nil }
        recording = nil
    }

    private func act(_ action: String, _ api: APIClient?) async {
        guard let s = session else { return }
        await run(api) { api in
            let r: HabitSession = try await api.post("/habit-sessions/\(s.id)/\(action)", [String: String]())
            self.session = r
        }
    }

    private func run(_ api: APIClient?, _ body: (APIClient) async throws -> Void) async {
        guard let api, !busy else { return }
        busy = true
        defer { busy = false }
        do { try await body(api); error = nil } catch {
            self.error = error.localizedDescription
            await refresh(api)  // e.g. another window changed it: show the real state
        }
    }
}

enum SessionTime {
    /// 1:05:09 or 12:03
    static func clock(_ s: Int) -> String {
        let h = s / 3600, m = s % 3600 / 60, sec = s % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%02d:%02d", m, sec)
    }

    /// "18 min 42 sec" · "1 h 5 min" · "25 min"
    static func words(_ s: Int) -> String {
        let h = s / 3600, m = s % 3600 / 60, sec = s % 60
        if h > 0 { return m > 0 ? "\(h) h \(m) min" : "\(h) h" }
        if m > 0 { return sec > 0 && m < 30 ? "\(m) min \(sec) sec" : "\(m) min" }
        return "\(sec) sec"
    }

    /// "2.5 h" · "45 min" for totals
    static func short(_ s: Int) -> String {
        if s >= 3600 { let h = Double(s) / 3600; return h >= 10 ? "\(Int(h.rounded())) h" : String(format: "%.1f h", h) }
        return "\(Int((Double(s) / 60).rounded())) min"
    }
}

func fmtAmount(_ v: Double) -> String { v == v.rounded() ? String(Int(v)) : String(format: "%.1f", v) }

// MARK: - Banner on the Habits page

/// The running timer: big clock, Pause / Resume, Stop. A stopped session that wasn't recorded yet (e.g. the
/// app was quit) comes back here with "Record progress".
struct HabitTimerBanner: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Environment(HabitTimerStore.self) private var timer
    let session: HabitSession
    @State private var confirmDiscard = false

    var body: some View {
        let stopped = session.status == "stopped"
        HStack(spacing: 16) {
            ZStack {
                Circle().fill(tint.opacity(0.15)).frame(width: 44, height: 44)
                Image(systemName: stopped ? "stop.fill" : session.isRunning ? "timer" : "pause.fill")
                    .font(.title3).foregroundStyle(tint)
                    .symbolEffect(.pulse, options: .repeating, isActive: session.isRunning)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(session.habitName ?? "Habit").font(.headline)
                Text(stateText).font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 12)
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                Text(SessionTime.clock(session.elapsed(at: ctx.date)))
                    .font(.system(size: 30, weight: .semibold, design: .rounded).monospacedDigit())
                    .foregroundStyle(stopped ? .secondary : .primary)
                    .contentTransition(.numericText())
            }
            .help("Time worked (pauses don't count)")
            HStack(spacing: 8) {
                if stopped {
                    Button("Discard", role: .destructive) { confirmDiscard = true }
                    Button { timer.recording = session } label: { Label("Record progress", systemImage: "square.and.pencil") }
                        .buttonStyle(.borderedProminent)
                } else {
                    if session.isRunning {
                        Button { Task { await timer.pause(api: api) } } label: { Label("Pause", systemImage: "pause.fill") }
                            .keyboardShortcut(.space, modifiers: [])
                    } else {
                        Button { Task { await timer.resume(api: api) } } label: { Label("Resume", systemImage: "play.fill") }
                            .keyboardShortcut(.space, modifiers: [])
                    }
                    Button { Task { await timer.stop(api: api) } } label: { Label("Stop", systemImage: "stop.fill") }
                        .buttonStyle(.borderedProminent).tint(.red)
                }
            }
            .controlSize(.large)
            .disabled(timer.busy)
        }
        .padding(16)
        .background(RoundedRectangle(cornerRadius: Layout.radius).fill(tint.opacity(0.08)))
        .overlay(RoundedRectangle(cornerRadius: Layout.radius).strokeBorder(tint.opacity(0.45), lineWidth: 1))
        .confirmationDialog("Discard this \(session.habitName ?? "habit") session?", isPresented: $confirmDiscard) {
            Button("Discard Session", role: .destructive) { Task { await timer.discard(api: api, events: events) } }
        } message: { Text("It won't be saved or counted in any statistics.") }
    }

    private var tint: Color {
        switch session.status {
        case "running": .accentColor
        case "paused": .orange
        default: .secondary
        }
    }

    private var stateText: String {
        let since = "started \(AppTime.time(session.startedAt))"
        switch session.status {
        case "running": return "Timer running · \(since)"
        case "paused": return "Paused · \(since)"
        default: return "Stopped · not recorded yet"
        }
    }
}

/// Small pill in the window toolbar while a session is open, so the timer stays visible on other screens.
struct HabitTimerPill: View {
    @Environment(HabitTimerStore.self) private var timer
    var open: () -> Void

    var body: some View {
        if let s = timer.session {
            Button(action: open) {
                HStack(spacing: 5) {
                    Image(systemName: s.isRunning ? "timer" : s.status == "paused" ? "pause.fill" : "stop.fill")
                        .foregroundStyle(s.isRunning ? Color.accentColor : .orange)
                    Text(s.habitName ?? "Habit").lineLimit(1)
                    TimelineView(.periodic(from: .now, by: 1)) { ctx in
                        Text(s.status == "stopped" ? "record" : SessionTime.clock(s.elapsed(at: ctx.date)))
                            .monospacedDigit().foregroundStyle(.secondary)
                    }
                }
                .padding(.horizontal, 4)
            }
            .help("Open Habits to pause, stop or record this session")
        }
    }
}

// MARK: - Record progress

struct RecordSessionSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    @Environment(HabitTimerStore.self) private var timer
    let session: HabitSession
    var habit: Habit?  // for the unit and target; looked up if not given
    var editing = false  // editing a recorded log entry instead of saving a new one
    var onSaved: () -> Void = {}

    @AppStorage("habitSessionAddToToday") private var addToToday = true
    @State private var loadedHabit: Habit?
    @State private var hours = 0
    @State private var minutes = 0
    @State private var seconds = 0
    @State private var progressText = ""
    @State private var note = ""
    @State private var startedAt = Date()
    @State private var confirmDiscard = false
    @State private var saving = false
    @State private var error: String?

    private var h: Habit? { habit ?? loadedHabit }
    private var unit: String { session.unit ?? h?.unit ?? "" }
    private var progress: Double? { Double(progressText.replacingOccurrences(of: ",", with: ".")) }
    private var progressInvalid: Bool { !progressText.trimmingCharacters(in: .whitespaces).isEmpty && (progress ?? -1) < 0 }

    var body: some View {
        Form {
            Section {
                LabeledContent("Habit", value: session.habitName ?? h?.name ?? "")
                if editing {
                    DatePicker("Started", selection: $startedAt, in: ...Date.now)
                } else {
                    LabeledContent("Date and time", value: "\(AppTime.date(session.startedAt, weekday: true)), \(AppTime.time(session.startedAt))–\(AppTime.time(session.endedAt ?? .now))")
                }
                LabeledContent("Time spent") {
                    HStack(spacing: 4) {
                        field($hours, "h", 0...23)
                        field($minutes, "min", 0...59)
                        field($seconds, "sec", 0...59)
                    }
                }
            }
            Section {
                LabeledContent("Progress") {
                    HStack {
                        TextField("Amount", text: $progressText, prompt: Text("e.g. 50"))
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 110)
                            .multilineTextAlignment(.trailing)
                        Text(unit.isEmpty ? "done" : unit).foregroundStyle(.secondary)
                    }
                }
                if !editing, let t = h?.targetValue {
                    let before = h?.stats?.todayValue ?? 0
                    Toggle(isOn: $addToToday) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Add to today's count")
                            Text("\(fmtAmount(before)) → \(fmtAmount(before + (progress ?? 0))) of \(fmtAmount(t)) \(unit). The habit is checked off only when the target is reached.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                TextField("Notes", text: $note, prompt: Text("What you did, how it felt, anything to remember (optional)"),
                          axis: .vertical)
                    .lineLimit(3...8)
            }
            if progressInvalid { Text("Enter a number for progress, or leave it empty.").font(.caption).foregroundStyle(.red) }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 480)
        .sheetTitle(editing ? "Edit Session" : "Record Progress")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button("Cancel") { dismiss() }
                    .help(editing ? "Keep the entry as it was" : "Close without saving; the stopped session waits on the Habits page")
            }
            ToolbarItem(placement: .destructiveAction) {
                Button(editing ? "Delete…" : "Discard…", role: .destructive) { confirmDiscard = true }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }.disabled(saving || progressInvalid)
            }
        }
        .confirmationDialog(editing ? "Delete this session?" : "Discard this session?", isPresented: $confirmDiscard) {
            Button(editing ? "Delete Session" : "Discard Session", role: .destructive) { Task { await discard() } }
        } message: {
            Text(editing ? "It's removed from the log and from the session statistics. Today's check-off isn't changed."
                         : "It won't be saved or counted in any statistics.")
        }
        .onAppear(perform: fill)
        .task {
            guard habit == nil, let api else { return }
            loadedHabit = try? await api.get("/habits/\(session.habitId)")
        }
    }

    private func field(_ v: Binding<Int>, _ label: String, _ range: ClosedRange<Int>) -> some View {
        HStack(spacing: 2) {
            TextField(label, value: v, format: .number)
                .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 44).multilineTextAlignment(.trailing)
                .onChange(of: v.wrappedValue) { v.wrappedValue = min(max(v.wrappedValue, range.lowerBound), range.upperBound) }
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
    }

    private func fill() {
        let total = session.elapsed()
        hours = total / 3600; minutes = total % 3600 / 60; seconds = total % 60
        progressText = session.progress.map(fmtAmount) ?? ""
        note = session.note ?? ""
        startedAt = session.startedAt
    }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        var body = SessionRecordInput(durationSeconds: hours * 3600 + minutes * 60 + seconds,
                                      progress: progress, note: note.trimmingCharacters(in: .whitespacesAndNewlines))
        if editing && abs(startedAt.timeIntervalSince(session.startedAt)) >= 1 { body.startedAt = startedAt }
        body.addToToday = !editing && addToToday && h?.targetValue != nil
        do {
            let _: HabitSession = try await api.put("/habit-sessions/\(session.id)", body)
            timer.finished(session.id)
            events.dataChanged()
            onSaved()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }

    private func discard() async {
        guard let api else { return }
        do {
            try await api.delete("/habit-sessions/\(session.id)")
            timer.finished(session.id)
            events.dataChanged()
            onSaved()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Progress log

/// Recorded sessions below the habit cards: pick a habit, see its totals, history chart and every session.
struct HabitProgressLog: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let habits: [Habit]
    @AppStorage("habitLogSelection") private var selectedId = 0
    @State private var entries: [HabitSession] = []
    @State private var daily: [SessionDay] = []
    @State private var more = false
    @State private var editing: HabitSession?
    @State private var deleting: HabitSession?
    @State private var error: String?

    private static let page = 20
    private var habit: Habit? { habits.first { $0.id == selectedId } ?? habits.first }

    var body: some View {
        Card(title: "Progress log", icon: "list.bullet.rectangle") {
            if habits.isEmpty { EmptyView() } else {
                Picker("Habit", selection: Binding(get: { habit?.id ?? 0 }, set: { selectedId = $0 })) {
                    ForEach(habits) { Text($0.name).tag($0.id) }
                }
                .pickerStyle(.segmented).labelsHidden()
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let h = habit {
                    summary(h)
                    if daily.contains(where: { $0.sessions > 0 }) { chart(h) }
                    list(h)
                }
            }
        }
        .task(id: "\(habit?.id ?? 0)|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { s in RecordSessionSheet(session: s, habit: habit, editing: true) }
        .confirmationDialog("Delete this session?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                            presenting: deleting) { s in
            Button("Delete Session", role: .destructive) { Task { await delete(s) } }
        } message: { _ in Text("It's removed from the log and from the session statistics. Today's check-off isn't changed.") }
    }

    // Totals for the selected habit
    private func summary(_ h: Habit) -> some View {
        let s = h.sessionStats
        let unit = h.unit ?? ""
        return Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 10) {
            GridRow {
                stat(s.map { fmtAmount($0.totalProgress) } ?? "0", unit.isEmpty ? "total progress" : "total \(unit)")
                stat(s.map { SessionTime.short($0.totalSeconds) } ?? "0 min", "total time")
                stat("\(s?.sessions ?? 0)", "sessions")
                stat(s?.averageSeconds.map(SessionTime.short) ?? "–", "average session")
            }
            GridRow {
                stat(s.map { fmtAmount($0.todayProgress) } ?? "0", "today · \(SessionTime.short(s?.todaySeconds ?? 0))")
                stat(s.map { fmtAmount($0.weekProgress) } ?? "0", "this week · \(SessionTime.short(s?.weekSeconds ?? 0))")
                stat(s.map { fmtAmount($0.monthProgress) } ?? "0", "this month · \(SessionTime.short(s?.monthSeconds ?? 0))")
                Color.clear.gridCellUnsizedAxes([.horizontal, .vertical])
            }
        }
    }

    private func stat(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.title3.weight(.semibold)).monospacedDigit()
            Text(label).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func chart(_ h: Habit) -> some View {
        let useTime = daily.allSatisfy { $0.progress == 0 }  // nothing measured: show minutes instead
        return VStack(alignment: .leading, spacing: 4) {
            Chart(daily, id: \.day) { d in
                BarMark(x: .value("Day", DayString.date(d.day) ?? .now, unit: .day),
                        y: .value(useTime ? "Minutes" : "Progress", useTime ? Double(d.seconds) / 60 : d.progress))
                    .foregroundStyle(Color.accentColor.gradient)
            }
            .frame(height: 90)
            Text(useTime ? "Minutes per day, last 30 days" : "\((h.unit ?? "progress").capitalized) per day, last 30 days")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private func list(_ h: Habit) -> some View {
        if entries.isEmpty {
            Text("No sessions yet. Press ▶ next to \(h.name) to start a timer; when you stop, record what you did.")
                .font(.callout).foregroundStyle(.secondary).padding(.vertical, 6)
        } else {
            VStack(spacing: 0) {
                ForEach(entries) { e in
                    if e.id != entries.first?.id { Divider() }
                    row(e)
                }
            }
            if more {
                Button("Show older sessions") { Task { await load(append: true) } }.buttonStyle(.link)
            }
        }
    }

    private func row(_ e: HabitSession) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(AppTime.date(e.startedAt, year: true, weekday: true)).font(.subheadline.weight(.semibold))
                    Text(AppTime.time(e.startedAt)).font(.subheadline).foregroundStyle(.secondary)
                    Text("·").foregroundStyle(.tertiary)
                    Label(SessionTime.words(e.durationSeconds ?? 0), systemImage: "clock").font(.subheadline)
                        .foregroundStyle(.secondary)
                }
                if let p = e.progress {
                    Text("Progress: **\(fmtAmount(p))** \(e.unit ?? "")").font(.callout)
                }
                if let n = e.note, !n.isEmpty {
                    Text(n).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 8)
            Button { editing = e } label: { Image(systemName: "pencil") }
                .buttonStyle(.borderless).foregroundStyle(.secondary).help("Edit this session")
            Button { deleting = e } label: { Image(systemName: "trash") }
                .buttonStyle(.borderless).foregroundStyle(.secondary).help("Delete this session")
        }
        .padding(.vertical, 8)
        .contentShape(Rectangle())
        .contextMenu {
            Button("Edit Session…") { editing = e }
            Button("Delete Session…", role: .destructive) { deleting = e }
        }
    }

    private func load(append: Bool = false) async {
        guard let api, let h = habit else { entries = []; daily = []; return }
        do {
            var q: [String: String?] = ["limit": "\(Self.page)"]
            if append, let last = entries.last { q["before_id"] = "\(last.id)" }
            let page: [HabitSession] = try await api.get("/habits/\(h.id)/sessions", query: q)
            if append { entries += page } else {
                entries = page
                daily = try await api.get("/habits/\(h.id)/sessions/daily", query: ["days": "30"])
            }
            more = page.count == Self.page
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func delete(_ s: HabitSession) async {
        do { try await api?.delete("/habit-sessions/\(s.id)"); events.dataChanged() }
        catch { self.error = error.localizedDescription }
    }
}
