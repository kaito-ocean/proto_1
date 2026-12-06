import SwiftUI

/// The Agent tab: the agent's workspace and transparent record — what it's doing, what waits for you,
/// what it did (journal + timeline), its research notes, reports, discoveries and memory.
struct AgentView: View {
    enum Tab: String, CaseIterable, Identifiable {
        case overview = "Overview", tasks = "Tasks", journal = "Journal", notes = "Notes", reports = "Reports",
             discoveries = "Discoveries", memory = "Memory"
        var id: String { rawValue }
    }

    @Environment(\.api) private var api
    @AppStorage("agentTab") private var tab: Tab = .overview
    @State private var newTask = false
    @State private var search = ""
    @State private var results: AgentSearchResults?
    @State private var searchError: String?
    @State private var openTask: AgentTask?
    @State private var openReport: Int?
    @State private var openNote: Int?

    var body: some View {
        VStack(spacing: 0) {
            PageActions {
                PageTabs(selection: $tab, tabs: Tab.allCases, label: "Agent section")
            } trailing: {
                // Flexible, so the row still fits next to seven tabs in a narrow (960 pt) window.
                SearchField(prompt: "Search journal, notes, reports…", text: $search) { Task { await runSearch() } }
                    .frame(minWidth: 140, maxWidth: 240)
                Button { newTask = true } label: { Label("New Task", systemImage: "plus") }
                    .primaryAction()
                    .keyboardShortcut("t", modifiers: [.command, .shift])
                    .help("New Task (⇧⌘T)")
            }
            if let searchError, !search.isEmpty {
                ErrorBanner(message: searchError, onDismiss: { self.searchError = nil },
                            onRetry: { Task { await runSearch() } })
                    .padding(.horizontal, Layout.page).padding(.bottom, Space.sm)
            }
            Group {
                if let results, !search.isEmpty {
                    AgentSearchView(query: search, results: results, openTask: { openTask = $0 }, openReport: { openReport = $0 },
                                    openNote: { openNote = $0; tab = .notes; self.search = ""; self.results = nil })
                } else {
                    switch tab {
                    case .overview: AgentOverviewTab(openTask: { openTask = $0 }, showTab: { tab = $0 })
                    case .tasks: AgentTasksTab(openTask: { openTask = $0 })
                    case .journal: AgentJournalTab(openTask: { id in Task { await open(taskId: id) } })
                    case .notes: AgentNotesTab(selected: $openNote)
                    case .reports: AgentReportsTab(selected: $openReport)
                    case .discoveries: AgentDiscoveriesTab()
                    case .memory: AgentMemoryTab()
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .navigationTitle("Agent")
        .onChange(of: search) { if search.isEmpty { results = nil; searchError = nil } }
        .onChange(of: openReport) { if openReport != nil, tab != .reports, search.isEmpty { tab = .reports } }
        .sheet(isPresented: $newTask) { NewAgentTaskSheet { openTask = $0 } }
        .sheet(item: $openTask) { t in
            AgentTaskDetail(taskId: t.id, openReport: { id in openTask = nil; search = ""; openReport = id; tab = .reports },
                            openNote: { id in openTask = nil; search = ""; openNote = id; tab = .notes })
        }
    }

    private func runSearch() async {
        guard search.trimmingCharacters(in: .whitespaces).count >= 2 else { results = nil; searchError = nil; return }
        do {
            results = try await api?.get("/agent/search", query: ["q": search])
            searchError = nil
        } catch is CancellationError {
        } catch {
            searchError = "Couldn’t search the agent’s records. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func open(taskId: Int) async {
        if let t: AgentTask = try? await api?.get("/agent/tasks/\(taskId)") { openTask = t }
    }
}

// MARK: - Shared bits

enum AgentUI {
    static func statusColor(_ s: String) -> Color {
        switch s {
        case "running", "in_progress": Theme.accent
        case "queued": Theme.textSecondary
        case "waiting_approval", "awaiting_approval", "paused": Theme.warning
        case "completed", "ok", "approved": Theme.success
        case "failed", "error": Theme.danger
        case "canceled", "rejected", "denied", "attempted", "expired", "limit": Theme.textMuted
        default: Theme.textSecondary
        }
    }

    static func statusLabel(_ s: String) -> String {
        switch s {
        case "waiting_approval", "awaiting_approval": "Needs approval"
        case "in_progress": "In progress"
        case "ok": "Done"
        case "attempted": "Attempted (not allowed)"
        case "denied": "Not allowed"
        default: s.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    /// Statuses that went as planned; everything else is worth a visible label, not only a coloured dot.
    static func isRoutine(_ s: String) -> Bool { ["completed", "ok", "approved"].contains(s) }

    /// "1 task", "3 tasks": English plural rules from the system (inflection), not a hand-made "s".
    static func count(_ n: Int, _ noun: String) -> String {
        String(AttributedString(localized: "^[\(n) \(noun)](inflect: true)").characters)
    }

    static func categoryIcon(_ c: String) -> String {
        switch c {
        case "research": "magnifyingglass"
        case "files": "folder"
        case "planning": "list.bullet.clipboard"
        case "analysis": "chart.bar.xaxis"
        case "automation": "gearshape.2"
        case "calendar": "calendar"
        case "habit analysis": "flame"
        case "discovery": "sparkle.magnifyingglass"
        case "notes": "note.text"
        case "memory": "brain"
        case "messaging": "paperplane"
        case "personal": "person"
        case "system": "slider.horizontal.3"
        default: "circle.dashed"
        }
    }

    static func kindLabel(_ k: String) -> String {
        switch k {
        case "quick": "Quick task"
        case "research": "Research"
        case "discovery": "Discovery"
        case "scheduled": "Scheduled"
        case "analysis": "Analysis"
        case "conversation": "Question"
        default: k.capitalized
        }
    }

    static func duration(_ seconds: Int) -> String {
        seconds >= 3600 ? "\(seconds / 3600) h \(seconds % 3600 / 60) min"
            : seconds >= 60 ? "\(seconds / 60) min \(seconds % 60) s" : "\(seconds) s"
    }

    static func when(_ d: Date) -> String {
        AppTime.calendar.isDateInToday(d) ? AppTime.time(d) : "\(AppTime.date(d)), \(AppTime.time(d))"
    }
}

struct StatusPill: View {
    let status: String
    var body: some View { StatusBadge(text: AgentUI.statusLabel(status), color: AgentUI.statusColor(status)) }
}

struct SourceLinks: View {
    let sources: [SourceLink]
    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            ForEach(Array(sources.enumerated()), id: \.offset) { _, s in
                if let u = s.url, let url = URL(string: u) {
                    HStack(spacing: Space.xs) {
                        let title = s.title?.isEmpty == false ? s.title! : u
                        Link(destination: url) {
                            Label(title, systemImage: "link").lineLimit(1).truncationMode(.middle)
                        }
                        .help(title)
                        if s.unverified == true {
                            Text("cited, but not opened by the agent").font(.smallText).foregroundStyle(Theme.warning)
                        }
                    }
                } else if let p = s.path ?? s.title {
                    Label(p, systemImage: "doc").lineLimit(1).truncationMode(.middle).help(p)
                }
            }
        }
        .font(.captionText)
    }
}

// MARK: - Overview

private struct AgentOverviewTab: View {
    @Environment(\.api) private var api
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(DataEvents.self) private var events
    var openTask: (AgentTask) -> Void
    var showTab: (AgentView.Tab) -> Void

    @State private var status: AgentStatus?
    @State private var approvals: [AgentApproval] = []
    @State private var recent: [AgentTask] = []
    @State private var today: [JournalEntry] = []
    @State private var discoveries: [AgentDiscovery] = []
    @State private var loaded = false
    @State private var error: String?

    private static let timelineLimit = 8
    private static let discoveryLimit = 3

    var body: some View {
        PageScroll {
            if !loaded {
                // Nothing loaded yet: no cards, so none of them can claim "no tasks" or "nothing yet today".
                Card {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load the agent",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    } else {
                        LoadingState()
                    }
                }
            } else {
                if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } }) }
                cards
            }
        }
        .task(id: events.dataVersion) { await load() }
        .task {  // live: real state from the backend every few seconds while this page is open
            while !Task.isCancelled {
                await Poll.wait(4)
                await load(light: true)
            }
        }
    }

    @ViewBuilder private var cards: some View {
        statusCard
        if !approvals.isEmpty { approvalsCard }
        if let s = status, !s.active.isEmpty {
            Card(title: "Active tasks", icon: "bolt.horizontal") {
                ForEach(s.active) { t in ActiveTaskRow(task: t, open: { openTask(t) }) { await load() } }
            }
        }
        AdaptiveColumns(minColumnWidth: 300) {
            Card(title: "Recent tasks", icon: "clock.arrow.circlepath", fillHeight: true,
                 actionTitle: "All", action: { showTab(.tasks) }) {
                if recent.isEmpty { CardEmpty(icon: "tray", text: "No finished tasks yet") }
                ForEach(recent.prefix(6)) { t in
                    Button { openTask(t) } label: {
                        HStack {
                            StatusPill(status: t.status)
                            Text(t.title).lineLimit(1)
                            Spacer()
                            Text(AgentUI.when(t.finishedAt ?? t.createdAt)).font(.captionText).foregroundStyle(.secondary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.press)
                }
            }
            Card(title: "Today’s timeline", icon: "timeline.selection", fillHeight: true,
                 actionTitle: "Journal", action: { showTab(.journal) }) {
                if today.isEmpty { CardEmpty(icon: "book.closed", text: "Nothing yet today") }
                ForEach(today.suffix(Self.timelineLimit)) { e in timelineRow(e) }
                if today.count > Self.timelineLimit {
                    Text("\(today.count - Self.timelineLimit) earlier in Journal")
                        .font(.captionText).foregroundStyle(Theme.textMuted)
                }
            }
        }
        if !discoveries.isEmpty {
            Card(title: "Recently discovered", icon: "sparkle.magnifyingglass", actionTitle: "All",
                 action: { showTab(.discoveries) }) {
                ForEach(discoveries.prefix(Self.discoveryLimit)) { d in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(d.topic).font(.label)
                        Text(d.description).font(.captionText).foregroundStyle(.secondary).lineLimit(2)
                    }
                    .accessibilityElement(children: .combine)
                }
                if discoveries.count > Self.discoveryLimit {
                    Text("\(discoveries.count - Self.discoveryLimit) more in Discoveries")
                        .font(.captionText).foregroundStyle(Theme.textMuted)
                }
            }
        }
        if let s = status, !s.nextSchedules.isEmpty {
            Card(title: "Coming up", icon: "calendar.badge.clock") {
                ForEach(s.nextSchedules) { sc in
                    HStack {
                        Text(sc.name)
                        Spacer()
                        if let n = sc.nextRunAt { Text(AgentUI.when(n)).font(.captionText).foregroundStyle(.secondary) }
                    }
                    .accessibilityElement(children: .combine)
                }
                Text("Background work runs while proto_1 is open or in the menu bar, and the Mac is awake.")
                    .font(.captionText).foregroundStyle(Theme.textMuted)
            }
        }
    }

    /// One journal line. The dot's colour is backed by a status label whenever something didn't go as planned.
    private func timelineRow(_ e: JournalEntry) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
            Text(AppTime.time(e.at)).font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 62, alignment: .trailing)
            Circle().fill(AgentUI.statusColor(e.status)).frame(width: 6, height: 6)
            Text(e.action).font(.secondaryText).lineLimit(1)
            if !AgentUI.isRoutine(e.status) { StatusPill(status: e.status) }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(AppTime.time(e.at)), \(e.action), \(AgentUI.statusLabel(e.status))")
    }

    private var statusCard: some View {
        Card {
            HStack(spacing: Space.lg) {
                ZStack {
                    Circle().fill(stateColor.opacity(0.15)).frame(width: 46, height: 46)
                    Image(systemName: stateIcon).font(.title3).foregroundStyle(stateColor)
                        .symbolEffect(.pulse, options: .repeating, isActive: status?.state == "working" && !reduceMotion)
                }
                .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(stateTitle).font(.cardTitle)
                    Text(stateDetail).font(.captionText).foregroundStyle(.secondary).lineLimit(2)
                }
                .accessibilityElement(children: .combine)
                Spacer()
                if let s = status {
                    VStack(alignment: .trailing, spacing: Space.xs) {
                        Text("\(s.mode.capitalized) mode").font(.label)
                        Text("\(AgentUI.count(s.actionsToday, "action")) today").font(.captionText).foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            if let p = status?.currentPage, let u = p.url {
                Label("\(p.label ?? "Reading"): \(u)", systemImage: "globe")
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    .help(u)
            }
        }
    }

    private var stateColor: Color {
        switch status?.state {
        case "working": Theme.accent
        case "waiting": Theme.warning
        case "off": Theme.textMuted
        default: Theme.success
        }
    }
    private var stateIcon: String {
        switch status?.state {
        case "working": "gearshape.2.fill"
        case "waiting": "hand.raised.fill"
        case "off": "pause.circle"
        default: "checkmark.circle"
        }
    }
    private var stateTitle: String {
        switch status?.state {
        case "working": "Working"
        case "waiting": "Waiting for your approval"
        case "off": "Agent is off"
        case nil: "Checking…"
        default: "Idle"
        }
    }
    private var stateDetail: String {
        guard let s = status else { return "" }
        if s.state == "off" { return "Turn it on in Settings → Agent." }
        if let running = s.active.first(where: { $0.status == "running" }) {
            return "\(running.title) — \(running.currentAction ?? "working")"
        }
        let queued = s.counts["queued"] ?? 0
        return queued > 0 ? "\(AgentUI.count(queued, "task")) queued" : "Ready for a task. Background research runs on its schedule."
    }

    private var approvalsCard: some View {
        Card(title: "Waiting for your approval", icon: "hand.raised") {
            ForEach(approvals) { a in ApprovalRow(approval: a) { await load() } }
        }
    }

    private func load(light: Bool = false) async {
        guard let api else { return }
        // Until everything has loaded once, every poll is a full load (so the page can leave its loading state).
        let light = light && loaded
        do {
            // All at once rather than one after another; only what changed is assigned (no redraw otherwise).
            async let s: AgentStatus = api.get("/agent/status")
            async let a: [AgentApproval] = api.get("/agent/approvals")
            async let j: [JournalEntry] = api.get("/agent/journal", query: ["day": DayString.from(.now)])
            if !light {
                async let r: [AgentTask] = api.get("/agent/tasks", query: ["status": "completed,failed,canceled", "limit": "8"])
                async let d: [AgentDiscovery] = api.get("/agent/discoveries")
                let (rv, dv) = try await (r, d)
                Array.update(&recent, rv)
                Array.update(&discoveries, dv)
            }
            let (sv, av, jv) = try await (s, a, j)
            Optional.update(&status, sv)
            Array.update(&approvals, av)
            Array.update(&today, jv)
            if !loaded { loaded = true }
            if error != nil { error = nil }
        } catch is CancellationError {
        } catch {
            guard !light else { return }  // a missed poll isn't worth a banner; the next one tries again
            self.error = loaded
                ? "Couldn’t refresh the agent; showing what loaded earlier. (\(error.localizedDescription))"
                : "proto_1’s backend didn’t answer. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

struct ApprovalRow: View {
    @Environment(\.api) private var api
    let approval: AgentApproval
    var changed: () async -> Void
    /// The decision being sent: true = approve, false = reject.
    @State private var deciding: Bool?
    @State private var lastChoice = true
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack(alignment: .top) {
                Image(systemName: "hand.raised.fill").foregroundStyle(Theme.warning).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(approval.summary).font(.secondaryText.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                    Text("\(approval.categoryLabel) · \(approval.taskTitle ?? "Agent task") · \(AgentUI.when(approval.createdAt))")
                        .font(.captionText).foregroundStyle(.secondary)
                }
                .accessibilityElement(children: .combine)
                Spacer()
                Button { Task { await decide(false) } } label: { LoadingLabel(title: "Reject", loading: deciding == false) }
                    .disabled(deciding != nil)
                Button { Task { await decide(true) } } label: { LoadingLabel(title: "Approve", loading: deciding == true) }
                    .primaryAction().disabled(deciding != nil)
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await decide(lastChoice) } })
            }
        }
        .padding(Space.md)
        .tintedPanel(Theme.warning, radius: Radius.md)
    }

    private func decide(_ ok: Bool) async {
        guard let api else { return }
        deciding = ok
        lastChoice = ok
        defer { deciding = nil }
        struct Body: Encodable { let approve: Bool }
        do {
            let _: AgentApproval = try await api.post("/agent/approvals/\(approval.id)", Body(approve: ok))
            error = nil
            await changed()
        } catch {
            self.error = "Couldn’t \(ok ? "approve" : "reject") this request. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

struct ActiveTaskRow: View {
    @Environment(\.api) private var api
    let task: AgentTask
    var open: () -> Void
    var changed: () async -> Void
    @State private var error: String?
    @State private var lastAction = ""

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack(alignment: .firstTextBaseline) {
                StatusPill(status: task.status)
                Button(action: open) { Text(task.title).font(.cardTitle).lineLimit(1) }.buttonStyle(.press)
                    .help(task.title)
                Text(AgentUI.kindLabel(task.kind)).font(.captionText).foregroundStyle(.secondary)
                Spacer()
                controls
            }
            Text(task.objective).font(.captionText).foregroundStyle(.secondary).lineLimit(2)
            if let a = task.currentAction {
                Label(a, systemImage: task.status == "running" ? "arrow.triangle.2.circlepath" : "info.circle")
                    .font(.secondaryText).lineLimit(1)
            }
            if let err = task.error, task.status == "paused" {
                Label(err, systemImage: "exclamationmark.triangle").font(.captionText).foregroundStyle(Theme.warning)
            }
            HStack(spacing: Space.lg) {
                if let l = task.limits {
                    meter("Tool calls", task.toolCalls, l.maxToolCalls)
                    meter("Pages", task.pagesRead, l.maxPages)
                    meter("Minutes", task.secondsUsed / 60, l.maxMinutes)
                }
                if let plan = task.plan, !plan.isEmpty {
                    Text("Plan \(plan.filter(\.done).count)/\(plan.count) marked done").font(.captionText).foregroundStyle(.secondary)
                }
            }
            // Its own line, so the meters never squeeze it in a narrow window.
            Text((task.startedAt.map { "Started \(AgentUI.when($0))" } ?? "Not started yet")
                 + (task.lastActivityAt.map { " · last activity \(AgentUI.when($0))" } ?? ""))
                .font(.captionText).foregroundStyle(Theme.textMuted)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await act(lastAction) } })
            }
        }
        .padding(.vertical, Space.xs)
    }

    /// Real counters against the task's limits (not a guess of "percent done").
    private func meter(_ label: String, _ used: Int, _ max: Int) -> some View {
        HStack(spacing: Space.xs) {
            ProgressView(value: Double(min(used, max)), total: Double(Swift.max(max, 1))).frame(width: 50)
            Text("\(label) \(used)/\(max)").font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(label): \(used) of \(max) used")
    }

    @ViewBuilder private var controls: some View {
        HStack(spacing: Space.xs) {
            if task.status == "paused" {
                IconButton(icon: "play.fill", help: "Resume task") { Task { await act("resume") } }
            } else if ["running", "queued", "waiting_approval"].contains(task.status) {
                IconButton(icon: "pause.fill", help: "Pause after the current step") { Task { await act("pause") } }
            }
            IconButton(icon: "xmark", help: "Cancel task") { Task { await act("cancel") } }
            IconButton(icon: "info.circle", help: "Show task details", action: open)
        }
    }

    private func act(_ a: String) async {
        guard let api else { return }
        lastAction = a
        do {
            let _: AgentTask = try await api.post("/agent/tasks/\(task.id)/\(a)", [String: String]())
            error = nil
            await changed()
        } catch {
            self.error = "Couldn’t \(a) “\(task.title)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

// MARK: - Tasks

private struct AgentTasksTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openTask: (AgentTask) -> Void
    enum Filter: String, CaseIterable { case active = "Active", completed = "Completed", failed = "Failed", all = "All" }
    @State private var filter: Filter = .active
    @State private var kind = "all"
    @State private var tasks: [AgentTask] = []
    @State private var loaded = false
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack {
                Picker("Status", selection: $filter) { ForEach(Filter.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                Picker("Kind", selection: $kind) {
                    Text("All kinds").tag("all")
                    ForEach(["quick", "research", "discovery", "scheduled", "analysis"], id: \.self) { Text(AgentUI.kindLabel($0)).tag($0) }
                }
                .fixedSize()
                Spacer()
            }
            .padding(.horizontal, Layout.page).padding(.top, Space.md)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    .padding(.horizontal, Layout.page)
            }
            List(tasks) { t in
                Button { openTask(t) } label: {
                    HStack(alignment: .top, spacing: Space.md) {
                        StatusPill(status: t.status).frame(width: 110, alignment: .leading)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(t.title).font(.rowTitle).lineLimit(1)
                            Text(t.currentAction ?? t.result ?? t.error ?? t.objective).font(.captionText)
                                .foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: Space.xxs) {
                            Text(AgentUI.kindLabel(t.kind)).font(.captionText)
                            Text(AgentUI.when(t.createdAt)).font(.captionText).foregroundStyle(.secondary)
                            Text("\(AgentUI.count(t.toolCalls, "tool call")) · \(AgentUI.count(t.pagesRead, "page"))")
                                .font(.smallText).foregroundStyle(Theme.textMuted)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.press)
            }
            .themedScroll()
            .overlay {
                if !loaded {
                    if error == nil { LoadingState() }
                } else if tasks.isEmpty {
                    EmptyState(icon: "tray", title: filter == .all ? "No tasks yet" : "No \(filter.rawValue.lowercased()) tasks",
                               message: emptyMessage)
                }
            }
        }
        .task(id: "\(filter)|\(kind)|\(events.dataVersion)") { await load() }
        .task {
            while !Task.isCancelled { await Poll.wait(5); if filter == .active { await load(quiet: true) } }
        }
    }

    private var emptyMessage: String? {
        if kind != "all" { return "Choose All kinds to see other tasks." }
        return filter == .active || filter == .all ? "Give the agent something to do with New Task." : nil
    }

    private func load(quiet: Bool = false) async {
        guard let api else { return }
        var q: [String: String?] = ["limit": "100"]
        switch filter {
        case .active: q["status"] = "queued,running,waiting_approval,paused"
        case .completed: q["status"] = "completed"
        case .failed: q["status"] = "failed,canceled"
        case .all: break
        }
        if kind != "all" { q["kind"] = kind }
        do {
            let new: [AgentTask] = try await api.get("/agent/tasks", query: q)
            Array.update(&tasks, new)
            if !loaded { loaded = true }
            if error != nil { error = nil }
        } catch is CancellationError {
        } catch {
            guard !quiet || !loaded else { return }  // a missed poll isn't worth a banner
            self.error = "Couldn’t load the agent’s tasks. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

struct AgentTaskDetail: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    let taskId: Int
    var openReport: (Int) -> Void
    var openNote: (Int) -> Void
    @State private var t: AgentTask?
    @State private var expanded: Set<Int> = []
    @State private var loadError: String?
    @State private var actionError: String?
    @State private var lastAction = ""
    @State private var acting = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(t?.title ?? "Task").font(.pageTitle).lineLimit(2)
                    .help(t?.title ?? "")
                    .accessibilityAddTraits(.isHeader)
                if let t { StatusPill(status: t.status) }
                Spacer()
                if let t { actions(t).disabled(acting) }
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding(Space.lg)
            Divider()
            ScrollView {
                if let t {
                    content(t)
                } else if let loadError {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load this task", message: loadError,
                               actionTitle: "Try Again") { Task { await load() } }
                } else {
                    LoadingState()
                }
            }
        }
        .frame(width: 720, height: 640)
        .task {
            await load()
            while !Task.isCancelled {
                await Poll.wait(3)
                if t?.isActive == true { await load() }
            }
        }
    }

    @ViewBuilder private func actions(_ t: AgentTask) -> some View {
        if t.status == "paused" { Button("Resume") { Task { await act("resume") } } }
        if ["running", "queued", "waiting_approval"].contains(t.status) { Button("Pause") { Task { await act("pause") } } }
        if t.isActive { Button("Cancel Task", role: .destructive) { Task { await act("cancel") } } }
        if ["failed", "canceled", "completed"].contains(t.status) { Button("Retry") { Task { await act("retry") } } }
    }

    private func content(_ t: AgentTask) -> some View {
        VStack(alignment: .leading, spacing: Space.lg) {
            if let actionError {
                ErrorBanner(message: actionError, onDismiss: { self.actionError = nil },
                            onRetry: { Task { await act(lastAction) } })
            }
            if let loadError {
                ErrorBanner(message: loadError, onDismiss: { self.loadError = nil }, onRetry: { Task { await load() } })
            }
            section("Objective") { Text(t.objective).textSelection(.enabled) }
            HStack(alignment: .top, spacing: Space.lg) {
                fact("Kind", AgentUI.kindLabel(t.kind))
                fact("From", t.origin == "user" ? "You" : t.origin.capitalized)
                fact("Started", t.startedAt.map(AgentUI.when) ?? "–")
                fact("Last activity", t.lastActivityAt.map(AgentUI.when) ?? "–")
                fact("Time used", AgentUI.duration(t.secondsUsed))
                if let m = t.model { fact("Model", m) }
            }
            if let l = t.limits {
                Text("Tool calls \(t.toolCalls)/\(l.maxToolCalls) · Pages \(t.pagesRead)/\(l.maxPages) · Limit \(l.maxMinutes) min")
                    .font(.captionText).foregroundStyle(.secondary)
            }
            if let a = t.currentAction, t.isActive { Label(a, systemImage: "arrow.triangle.2.circlepath").font(.secondaryText) }
            if let approvals = t.approvals?.filter({ $0.status == "pending" }), !approvals.isEmpty {
                ForEach(approvals) { a in ApprovalRow(approval: a) { await load(); events.dataChanged() } }
            }
            if let r = t.result { section(t.status == "completed" ? "Result" : "Last answer") { Text(r).textSelection(.enabled) } }
            if let e = t.error { section("Error") { Text(e).foregroundStyle(Theme.danger).textSelection(.enabled) } }
            let noteIds = t.noteIds ?? []
            if t.reportId != nil || !noteIds.isEmpty {
                HStack {
                    if let rid = t.reportId { Button("Open Report") { openReport(rid) } }
                    ForEach(Array(noteIds.enumerated()), id: \.element) { i, nid in
                        Button(noteIds.count == 1 ? "Open Note" : "Open Note \(i + 1)") { openNote(nid) }
                    }
                }
            }
            if let plan = t.plan, !plan.isEmpty {
                section("Plan") {
                    ForEach(Array(plan.enumerated()), id: \.offset) { i, p in
                        Label("\(i + 1). \(p.step)", systemImage: p.done ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(p.done ? Theme.textSecondary : Theme.textPrimary)
                            .accessibilityValue(p.done ? "marked done" : "not done")
                    }
                    Text("Steps are marked done by the agent itself.").font(.smallText).foregroundStyle(Theme.textMuted)
                }
            }
            if let steps = t.steps, !steps.isEmpty {
                section("Tool calls (\(steps.count))") {
                    ForEach(steps) { s in stepRow(s) }
                }
            }
            if let src = t.sources, !src.isEmpty {
                section("Sources read (\(src.count))") {
                    SourceLinks(sources: src.map { SourceLink(title: $0.title, url: $0.url, kind: $0.kind) })
                }
            }
        }
        .padding(Space.lg)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func stepRow(_ s: AgentStep) -> some View {
        let open = expanded.contains(s.id)
        return VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                if open { expanded.remove(s.id) } else { expanded.insert(s.id) }
            } label: {
                HStack(spacing: Space.sm) {
                    Image(systemName: open ? "chevron.down" : "chevron.right").font(.smallText).accessibilityHidden(true)
                    Text(AppTime.time(s.startedAt)).font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                    Text(s.tool).font(.secondaryText.monospaced())
                    StatusPill(status: s.status)
                    if let p = s.purpose { Text(p).font(.captionText).foregroundStyle(.secondary).lineLimit(1) }
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            .accessibilityValue(open ? "Expanded" : "Collapsed")
            if open {
                VStack(alignment: .leading, spacing: Space.xs) {
                    if let p = s.purpose { Text(p).font(.captionText).textSelection(.enabled) }  // in full: the row cuts it off
                    if let a = s.arguments, !a.isEmpty {
                        Text("Arguments: " + JSONValue.object(a).text).font(.captionText.monospaced()).textSelection(.enabled)
                    }
                    if let e = s.error { Text(e).font(.captionText).foregroundStyle(Theme.danger).textSelection(.enabled) }
                    if let o = s.output {
                        Text(o.prefix(3000)).font(.captionText.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                        if o.count > 3000 {
                            Text("Output shortened to the first 3,000 characters.").font(.smallText).foregroundStyle(Theme.textMuted)
                        }
                    }
                }
                .padding(Space.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
                .insetBackground(radius: Radius.sm)
            }
        }
    }

    private func section<C: View>(_ title: String, @ViewBuilder _ c: () -> C) -> some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Overline(title).accessibilityAddTraits(.isHeader)
            c()
        }
    }

    private func fact(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(label).font(.smallText).foregroundStyle(.secondary)
            Text(value).font(.secondaryText).lineLimit(1).help(value)
        }
        .accessibilityElement(children: .combine)
    }

    private func load() async {
        guard let api else { return }
        do {
            let new: AgentTask = try await api.get("/agent/tasks/\(taskId)")
            t = new
            if loadError != nil { loadError = nil }
        } catch is CancellationError {
        } catch {
            loadError = t == nil
                ? "proto_1’s backend didn’t answer. Try again in a moment. (\(error.localizedDescription))"
                : "Couldn’t refresh this task; showing what loaded earlier. (\(error.localizedDescription))"
        }
    }

    private func act(_ a: String) async {
        guard let api else { return }
        lastAction = a
        acting = true
        defer { acting = false }
        do {
            let _: AgentTask = try await api.post("/agent/tasks/\(taskId)/\(a)", [String: String]())
            actionError = nil
            events.dataChanged()
            if a == "retry" { dismiss() } else { await load() }
        } catch {
            actionError = "Couldn’t \(a) the task. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

// MARK: - New task

struct NewAgentTaskSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    var created: (AgentTask) -> Void
    @State private var objective = ""
    @State private var kind = "auto"
    @State private var project = ""
    @State private var guess: String?
    @State private var error: String?
    @State private var saving = false

    var body: some View {
        Form {
            TextField("What should the agent do?", text: $objective,
                      prompt: Text("e.g. Explore current developments in open-source AI agents, compare their architectures and prepare a report"),
                      axis: .vertical)
                .lineLimit(4...10)
            Picker("Kind", selection: $kind) {
                Text("Decide automatically" + (guess.map { " (\(AgentUI.kindLabel($0)))" } ?? "")).tag("auto")
                Text("Quick task").tag("quick")
                Text("Research (multi-step, with a report)").tag("research")
                Text("Analysis of my schedule, tasks and habits").tag("analysis")
            }
            TextField("Project (optional)", text: $project, prompt: Text("Groups related tasks, notes and journal entries"))
            if guess == "autonomous" {
                Label("This sounds recurring. For repeated runs, add a schedule in Settings → Agent → Schedules; this task runs once now.",
                      systemImage: "repeat").font(.captionText).foregroundStyle(.secondary)
            }
            if guess == "conversation" {
                Label("This looks like a quick question; the agent will just answer it. The AI Assistant chat works too.",
                      systemImage: "bubble.left").font(.captionText).foregroundStyle(.secondary)
            }
            Text("The agent follows your permissions in Settings → Agent. Anything that needs approval waits in Overview (and Telegram, if on).")
                .font(.captionText).foregroundStyle(.secondary)
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .sheetTitle("New Agent Task")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Start") { Task { await save() } }
                    .disabled(saving || objective.trimmingCharacters(in: .whitespacesAndNewlines).count < 3)
            }
        }
        .task(id: objective) {
            try? await Task.sleep(for: .milliseconds(500))
            guard objective.count >= 3, let api else { guess = nil; return }
            struct Body: Encodable { let objective: String }
            struct Out: Decodable { let kind: String }
            let o: Out? = try? await api.post("/agent/classify", Body(objective: objective))
            guess = o?.kind
        }
    }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        struct Body: Encodable { let objective: String; let kind: String; let project: String? }
        do {
            let t: AgentTask = try await api.post("/agent/tasks", Body(objective: objective, kind: kind,
                                                                       project: project.isEmpty ? nil : project))
            events.dataChanged()
            dismiss()
            created(t)
        } catch {
            self.error = "Couldn’t start the task. Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }
}

// MARK: - Search

private struct AgentSearchView: View {
    let query: String
    let results: AgentSearchResults
    var openTask: (AgentTask) -> Void
    var openReport: (Int) -> Void
    var openNote: (Int) -> Void

    private var isEmpty: Bool {
        results.tasks.isEmpty && results.notes.isEmpty && results.reports.isEmpty && results.journal.isEmpty
            && results.discoveries.isEmpty
    }

    var body: some View {
        if isEmpty {
            EmptyState(icon: "magnifyingglass", title: "No results for “\(query)”",
                       message: "Try other words, or clear the search to go back.")
        } else {
            List {
                if !results.tasks.isEmpty {
                    Section("Tasks") { ForEach(results.tasks) { t in Button(t.title) { openTask(t) }.buttonStyle(.link) } }
                }
                if !results.notes.isEmpty {
                    Section("Research notes") { ForEach(results.notes) { n in Button(n.title) { openNote(n.id) }.buttonStyle(.link) } }
                }
                if !results.reports.isEmpty {
                    Section("Reports") { ForEach(results.reports) { r in Button(r.title) { openReport(r.id) }.buttonStyle(.link) } }
                }
                if !results.discoveries.isEmpty {
                    Section("Discoveries") { ForEach(results.discoveries) { d in Text(d.topic) } }
                }
                if !results.journal.isEmpty {
                    Section("Journal") {
                        ForEach(results.journal) { e in
                            HStack {
                                Text(AgentUI.when(e.at)).font(.captionText).foregroundStyle(.secondary)
                                    .frame(width: 120, alignment: .leading)
                                Text(e.action).lineLimit(1)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
            .themedScroll()
        }
    }
}
