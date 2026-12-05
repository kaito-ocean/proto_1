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
    /// The action that failed, so the error banner's Try Again can run it again.
    private var failed: ((APIClient?) async -> Void)?
    var canRetry: Bool { failed != nil }

    func refresh(_ api: APIClient?) async {
        guard let api, let r: ActiveHabitSession = try? await api.get("/habit-sessions/active") else { return }
        session = r.session
    }

    func start(_ habit: Habit, api: APIClient?) async {
        await run("start the timer for “\(habit.name)”", api, again: { [weak self] in await self?.start(habit, api: $0) }) { api in
            let s: HabitSession = try await api.post("/habits/\(habit.id)/sessions", [String: String]())
            self.session = s
        }
    }

    func pause(api: APIClient?) async { await act("pause", api) }
    func resume(api: APIClient?) async { await act("resume", api) }

    /// Run the failed action again (the error banner's Try Again).
    func retry(api: APIClient?) async {
        guard let again = failed else { return }
        await again(api)
    }

    /// Stop the clock and open the recording sheet.
    func stop(api: APIClient?) async {
        await act("stop", api)
        if let s = session, s.status == "stopped" { recording = s }
    }

    func discard(api: APIClient?, events: DataEvents) async {
        guard let s = session else { return }
        await run("discard the session", api, again: { [weak self] in await self?.discard(api: $0, events: events) }) { api in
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
        await run("\(action) the timer", api, again: { [weak self] in await self?.act(action, $0) }) { api in
            let r: HabitSession = try await api.post("/habit-sessions/\(s.id)/\(action)", [String: String]())
            self.session = r
        }
    }

    /// `what` finishes "Couldn’t …" in the error message; `again` is what Try Again runs.
    private func run(_ what: String, _ api: APIClient?, again: @escaping (APIClient?) async -> Void,
                     _ body: (APIClient) async throws -> Void) async {
        guard let api, !busy else { return }
        busy = true
        defer { busy = false }
        do { try await body(api); error = nil; failed = nil } catch {
            self.error = "Couldn’t \(what). Try again in a moment. (\(error.localizedDescription))"
            failed = again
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
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(DataEvents.self) private var events
    @Environment(HabitTimerStore.self) private var timer
    let session: HabitSession
    @State private var confirmDiscard = false

    var body: some View {
        let stopped = session.status == "stopped"
        HStack(spacing: Space.lg) {
            ZStack {
                Circle().fill(tint.opacity(0.15)).frame(width: 44, height: 44)
                Image(systemName: stopped ? "stop.fill" : session.isRunning ? "timer" : "pause.fill")
                    .font(.title3).foregroundStyle(tint)
                    .symbolEffect(.pulse, options: .repeating, isActive: session.isRunning && !reduceMotion)
            }
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(session.habitName ?? "Habit").font(.cardTitle)
                Text(stateText).font(.captionText).foregroundStyle(.secondary)
            }
            Spacer(minLength: Space.md)
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                let elapsed = session.elapsed(at: ctx.date)
                Text(SessionTime.clock(elapsed))
                    .font(.display)
                    .foregroundStyle(stopped ? .secondary : .primary)
                    .contentTransition(.numericText())
                    .accessibilityLabel("Time worked: \(SessionTime.words(elapsed))")
            }
            HStack(spacing: Space.sm) {
                if stopped {
                    Button("Discard", role: .destructive) { confirmDiscard = true }
                    Button { timer.recording = session } label: { Label("Record Progress", systemImage: "square.and.pencil") }
                        .primaryAction()
                } else {
                    if session.isRunning {
                        Button { Task { await timer.pause(api: api) } } label: { Label("Pause", systemImage: "pause.fill") }
                            .keyboardShortcut(.space, modifiers: [])
                    } else {
                        Button { Task { await timer.resume(api: api) } } label: { Label("Resume", systemImage: "play.fill") }
                            .keyboardShortcut(.space, modifiers: [])
                    }
                    Button { Task { await timer.stop(api: api) } } label: { Label("Stop", systemImage: "stop.fill") }
                        .primaryAction()
                }
            }
            .controlSize(.large)
            .disabled(timer.busy)
        }
        .padding(Space.lg)
        .tintedPanel(tint)
        .confirmationDialog("Discard this “\(session.habitName ?? "habit")” session?", isPresented: $confirmDiscard) {
            Button("Discard Session", role: .destructive) { Task { await timer.discard(api: api, events: events) } }
        } message: { Text("It won’t be saved or counted in any statistics.") }
    }

    private var tint: Color {
        switch session.status {
        case "running": Theme.accent
        case "paused": Theme.warning
        default: Theme.textSecondary
        }
    }

    private var stateText: String {
        let since = "started \(AppTime.time(session.startedAt)) · pauses don’t count"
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
                HStack(spacing: Space.xs) {
                    Image(systemName: s.isRunning ? "timer" : s.status == "paused" ? "pause.fill" : "stop.fill")
                        .foregroundStyle(s.isRunning ? Theme.accent : Theme.warning)
                    Text(s.habitName ?? "Habit").lineLimit(1)
                    TimelineView(.periodic(from: .now, by: 1)) { ctx in
                        Text(s.status == "stopped" ? "Not recorded" : SessionTime.clock(s.elapsed(at: ctx.date)))
                            .monospacedDigit().foregroundStyle(.secondary)
                    }
                }
                .padding(.horizontal, Space.xs)
            }
            .help("Open Habits to pause, stop or record this session")
            .accessibilityLabel("\(s.habitName ?? "Habit") timer, \(s.isRunning ? "running" : s.status == "paused" ? "paused" : "stopped, not recorded")")
            .accessibilityHint("Opens Habits")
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
                    HStack(spacing: Space.xs) {
                        field($hours, "h", "Hours", 0...23)
                        field($minutes, "min", "Minutes", 0...59)
                        field($seconds, "sec", "Seconds", 0...59)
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
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text("Add to today’s count")
                            Text("\(fmtAmount(before)) → \(fmtAmount(before + (progress ?? 0))) of \(fmtAmount(t)) \(unit). The habit is checked off only when the target is reached.")
                                .font(.captionText).foregroundStyle(.secondary)
                        }
                    }
                }
                TextField("Notes", text: $note, prompt: Text("What you did, how it felt, anything to remember (optional)"),
                          axis: .vertical)
                    .lineLimit(3...8)
            } footer: {
                if !editing {
                    Text("Cancel keeps the stopped session on the Habits page, so you can record it later.")
                        .font(.captionText).foregroundStyle(.secondary)
                }
            }
            if progressInvalid { ErrorBanner(message: "Enter a number for progress, such as 50, or leave it empty.") }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(editing ? "Edit Session" : "Record Progress")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button("Cancel") { dismiss() }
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
            Text(editing ? "It’s removed from the log and from the session statistics. Today’s check-off isn’t changed."
                         : "It won’t be saved or counted in any statistics.")
        }
        .onAppear(perform: fill)
        .task {
            guard habit == nil, let api else { return }
            loadedHabit = try? await api.get("/habits/\(session.habitId)")
        }
    }

    private func field(_ v: Binding<Int>, _ label: String, _ name: String, _ range: ClosedRange<Int>) -> some View {
        HStack(spacing: Space.xxs) {
            TextField(name, value: v, format: .number)
                .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 44).multilineTextAlignment(.trailing)
                .onChange(of: v.wrappedValue) { v.wrappedValue = min(max(v.wrappedValue, range.lowerBound), range.upperBound) }
            Text(label).font(.captionText).foregroundStyle(.secondary).accessibilityHidden(true)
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
        } catch { self.error = "Couldn’t save this session. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func discard() async {
        guard let api else { return }
        do {
            try await api.delete("/habit-sessions/\(session.id)")
            timer.finished(session.id)
            events.dataChanged()
            onSaved()
            dismiss()
        } catch {
            self.error = "Couldn’t \(editing ? "delete" : "discard") this session. Try again in a moment. (\(error.localizedDescription))"
        }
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
    @State private var more = false
    @State private var editing: HabitSession?
    @State private var deleting: HabitSession?
    @State private var loadedFor: Int?  // the habit whose sessions are showing (nil while the first page loads)
    @State private var error: String?

    private static let page = 20
    private var habit: Habit? { habits.first { $0.id == selectedId } ?? habits.first }

    var body: some View {
        Card(title: "Sessions", icon: "list.bullet.rectangle") {
            if habits.isEmpty { EmptyView() } else {
                // Segments while every habit fits; a menu when there are too many for the card's width.
                ViewThatFits(in: .horizontal) {
                    habitPicker.pickerStyle(.segmented)
                    habitPicker.pickerStyle(.menu).fixedSize()
                }
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                }
                if let h = habit {
                    totals(h)
                    if loadedFor == h.id { list(h) } else if error == nil { LoadingState(text: "Loading sessions…") }
                }
            }
        }
        .task(id: "\(habit?.id ?? 0)|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { s in RecordSessionSheet(session: s, habit: habit, editing: true) }
        .confirmationDialog("Delete this session?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                            presenting: deleting) { s in
            Button("Delete Session", role: .destructive) { Task { await delete(s) } }
        } message: { _ in Text("It’s removed from the log and from the session statistics. Today’s check-off isn’t changed.") }
    }

    private var habitPicker: some View {
        Picker("Habit", selection: Binding(get: { habit?.id ?? 0 }, set: { selectedId = $0 })) {
            ForEach(habits) { Text($0.name).tag($0.id) }
        }
        .labelsHidden()
    }

    /// One line of totals for the selected habit (the graph above shows progress over time).
    private func totals(_ h: Habit) -> some View {
        let s = h.sessionStats
        let unit = h.unit ?? ""
        var parts = [String(AttributedString(localized: "^[\(s?.sessions ?? 0) session](inflect: true)").characters),
                     SessionTime.short(s?.totalSeconds ?? 0) + " in total"]
        if let p = s?.totalProgress, p > 0 { parts.append("\(fmtAmount(p)) \(unit)".trimmingCharacters(in: .whitespaces)) }
        if let a = s?.averageSeconds { parts.append("average \(SessionTime.short(a))") }
        if let w = s?.weekProgress, w > 0 { parts.append("\(fmtAmount(w)) \(unit) this week".replacingOccurrences(of: "  ", with: " ")) }
        return Text(parts.joined(separator: " · ")).font(.secondaryText).foregroundStyle(.secondary)
    }

    @ViewBuilder private func list(_ h: Habit) -> some View {
        if entries.isEmpty {
            Text("No sessions yet. Press ▶ next to \(h.name) to start a timer; when you stop, record what you did.")
                .font(.secondaryText).foregroundStyle(.secondary).padding(.vertical, Space.sm)
        } else {
            VStack(spacing: 0) {
                ForEach(entries) { e in
                    if e.id != entries.first?.id { Divider() }
                    row(e)
                }
            }
            if more {
                Button("Show Older Sessions") { Task { await load(append: true) } }.tertiaryAction()
            }
        }
    }

    private func row(_ e: HabitSession) -> some View {
        HStack(alignment: .top, spacing: Space.md) {
            VStack(alignment: .leading, spacing: Space.xs) {
                HStack(spacing: Space.sm) {
                    Text(AppTime.date(e.startedAt, year: true, weekday: true)).font(.rowTitle)
                    Text(AppTime.time(e.startedAt)).font(.secondaryText).foregroundStyle(.secondary)
                    Text("·").foregroundStyle(Theme.textMuted).accessibilityHidden(true)
                    Label(SessionTime.words(e.durationSeconds ?? 0), systemImage: "clock").font(.secondaryText)
                        .foregroundStyle(.secondary)
                }
                if let p = e.progress {
                    Text("Progress: **\(fmtAmount(p))** \(e.unit ?? "")").font(.secondaryText)
                }
                if let n = e.note, !n.isEmpty {
                    Text(n).font(.secondaryText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: Space.sm)
            IconButton(icon: "pencil", help: "Edit the session of \(AppTime.date(e.startedAt, weekday: true))") { editing = e }
            IconButton(icon: "trash", help: "Delete the session of \(AppTime.date(e.startedAt, weekday: true))", role: .destructive) { deleting = e }
        }
        .padding(.vertical, Space.sm)
        .contentShape(Rectangle())
        .contextMenu {
            Button("Edit Session…") { editing = e }
            Button("Delete Session…", role: .destructive) { deleting = e }
        }
    }

    private func load(append: Bool = false) async {
        guard let api, let h = habit else { entries = []; return }
        do {
            var q: [String: String?] = ["limit": "\(Self.page)"]
            if append, let last = entries.last { q["before_id"] = "\(last.id)" }
            let page: [HabitSession] = try await api.get("/habits/\(h.id)/sessions", query: q)
            if append { entries += page } else { entries = page }
            more = page.count == Self.page
            loadedFor = h.id
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load the sessions for “\(h.name)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete(_ s: HabitSession) async {
        do { try await api?.delete("/habit-sessions/\(s.id)"); events.dataChanged() }
        catch { self.error = "Couldn’t delete that session. Try again in a moment. (\(error.localizedDescription))" }
    }
}
