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
    @State private var openTask: AgentTask?
    @State private var openReport: Int?
    @State private var openNote: Int?

    var body: some View {
        VStack(spacing: 0) {
            PageActions {
                PageTabs(selection: $tab, tabs: Tab.allCases, label: "Agent section")
            } trailing: {
                SearchField(prompt: "Search journal, notes, reports…", text: $search) { Task { await runSearch() } }
                    .frame(width: 240)
                Button { newTask = true } label: { Label("New Task", systemImage: "plus") }
                    .primaryAction()
                    .keyboardShortcut("t", modifiers: [.command, .shift])
                    .help("Give the agent a task (⇧⌘T)")
            }
            Group {
                if let results, !search.isEmpty {
                    AgentSearchView(results: results, openTask: { openTask = $0 }, openReport: { openReport = $0 },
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
        .onChange(of: search) { if search.isEmpty { results = nil } }
        .onChange(of: openReport) { if openReport != nil, tab != .reports, search.isEmpty { tab = .reports } }
        .sheet(isPresented: $newTask) { NewAgentTaskSheet { openTask = $0 } }
        .sheet(item: $openTask) { t in
            AgentTaskDetail(taskId: t.id, openReport: { id in openTask = nil; search = ""; openReport = id; tab = .reports },
                            openNote: { id in openTask = nil; search = ""; openNote = id; tab = .notes })
        }
    }

    private func runSearch() async {
        guard search.trimmingCharacters(in: .whitespaces).count >= 2 else { results = nil; return }
        results = try? await api?.get("/agent/search", query: ["q": search])
    }

    private func open(taskId: Int) async {
        if let t: AgentTask = try? await api?.get("/agent/tasks/\(taskId)") { openTask = t }
    }
}

// MARK: - Shared bits

enum AgentUI {
    static func statusColor(_ s: String) -> Color {
        switch s {
        case "running", "in_progress": .accentColor
        case "queued": .secondary
        case "waiting_approval", "awaiting_approval", "paused": Theme.warning
        case "completed", "ok", "approved": Theme.success
        case "failed", "error": Theme.danger
        case "canceled", "rejected", "denied", "attempted", "expired", "limit": Theme.textMuted
        default: .secondary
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
                        Link(destination: url) {
                            Label(s.title?.isEmpty == false ? s.title! : u, systemImage: "link")
                                .lineLimit(1).truncationMode(.middle)
                        }
                        if s.unverified == true {
                            Text("not opened by the agent").font(.caption2).foregroundStyle(Theme.warning)
                                .help("The agent cited this link but never actually opened it")
                        }
                    }
                } else if let p = s.path ?? s.title {
                    Label(p, systemImage: "doc").lineLimit(1).truncationMode(.middle)
                }
            }
        }
        .font(.caption)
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
    @State private var error: String?

    var body: some View {
        PageScroll {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                statusCard
                if !approvals.isEmpty { approvalsCard }
                if let s = status, !s.active.isEmpty {
                    Card(title: "Active tasks", icon: "bolt.horizontal") {
                        ForEach(s.active) { t in ActiveTaskRow(task: t, open: { openTask(t) }) { await load() } }
                    }
                }
                HStack(alignment: .top, spacing: Layout.gap) {
                    Card(title: "Recent tasks", icon: "clock.arrow.circlepath", fillHeight: true,
                         actionTitle: "All", action: { showTab(.tasks) }) {
                        if recent.isEmpty { Text("No finished tasks yet.").foregroundStyle(.secondary).font(.callout) }
                        ForEach(recent.prefix(6)) { t in
                            Button { openTask(t) } label: {
                                HStack {
                                    StatusPill(status: t.status)
                                    Text(t.title).lineLimit(1)
                                    Spacer()
                                    Text(AgentUI.when(t.finishedAt ?? t.createdAt)).font(.caption).foregroundStyle(.secondary)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .frame(maxWidth: .infinity)
                    Card(title: "Today's timeline", icon: "timeline.selection", fillHeight: true,
                         actionTitle: "Journal", action: { showTab(.journal) }) {
                        if today.isEmpty { Text("Nothing yet today.").foregroundStyle(.secondary).font(.callout) }
                        ForEach(today.suffix(8)) { e in
                            HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                                Text(AppTime.time(e.at)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                    .frame(width: 62, alignment: .trailing)
                                Circle().fill(AgentUI.statusColor(e.status)).frame(width: 6, height: 6)
                                Text(e.action).font(.callout).lineLimit(1)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity)
                }
                .fixedSize(horizontal: false, vertical: true)
                if !discoveries.isEmpty {
                    Card(title: "Recently discovered", icon: "sparkle.magnifyingglass", actionTitle: "All",
                         action: { showTab(.discoveries) }) {
                        ForEach(discoveries.prefix(3)) { d in
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Text(d.topic).font(.subheadline.weight(.semibold))
                                Text(d.description).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            }
                        }
                    }
                }
                if let s = status, !s.nextSchedules.isEmpty {
                    Card(title: "Coming up", icon: "calendar.badge.clock") {
                        ForEach(s.nextSchedules) { sc in
                            HStack {
                                Text(sc.name)
                                Spacer()
                                if let n = sc.nextRunAt { Text(AgentUI.when(n)).font(.caption).foregroundStyle(.secondary) }
                            }
                        }
                        Text("Background work runs while sudoAI is open or in the menu bar, and the Mac is awake.")
                            .font(.caption).foregroundStyle(Theme.textMuted)
                    }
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

    private var statusCard: some View {
        Card {
            HStack(spacing: Space.lg) {
                ZStack {
                    Circle().fill(stateColor.opacity(0.15)).frame(width: 46, height: 46)
                    Image(systemName: stateIcon).font(.title3).foregroundStyle(stateColor)
                        .symbolEffect(.pulse, options: .repeating, isActive: status?.state == "working" && !reduceMotion)
                }
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(stateTitle).font(.headline)
                    Text(stateDetail).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                }
                Spacer()
                if let s = status {
                    VStack(alignment: .trailing, spacing: Space.xs) {
                        Text("\(s.mode.capitalized) mode").font(.subheadline.weight(.medium))
                        Text("\(s.actionsToday) actions today").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if let p = status?.currentPage, let u = p.url {
                Label("\(p.label ?? "Reading"): \(u)", systemImage: "globe")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
        }
    }

    private var stateColor: Color {
        switch status?.state {
        case "working": .accentColor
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
        return queued > 0 ? "\(queued) task\(queued == 1 ? "" : "s") queued" : "Ready for a task. Background research runs on its schedule."
    }

    private var approvalsCard: some View {
        Card(title: "Waiting for your approval", icon: "hand.raised") {
            ForEach(approvals) { a in ApprovalRow(approval: a) { await load() } }
        }
    }

    private func load(light: Bool = false) async {
        guard let api else { return }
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
            if error != nil { error = nil }
        } catch is CancellationError {
        } catch { if !light { self.error = error.localizedDescription } }
    }
}

struct ApprovalRow: View {
    @Environment(\.api) private var api
    let approval: AgentApproval
    var changed: () async -> Void
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack(alignment: .top) {
                Image(systemName: "hand.raised.fill").foregroundStyle(Theme.warning)
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(approval.summary).font(.callout.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                    Text("\(approval.categoryLabel) · \(approval.taskTitle ?? "Agent task") · \(AgentUI.when(approval.createdAt))")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Reject") { Task { await decide(false) } }.disabled(busy)
                Button("Approve") { Task { await decide(true) } }.primaryAction().disabled(busy)
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        }
        .padding(Space.md)
        .background(RoundedRectangle(cornerRadius: Layout.smallRadius).fill(Theme.warning.opacity(0.08)))
    }

    private func decide(_ ok: Bool) async {
        busy = true
        defer { busy = false }
        struct Body: Encodable { let approve: Bool }
        do {
            let _: AgentApproval = try await api!.post("/agent/approvals/\(approval.id)", Body(approve: ok))
            await changed()
        } catch { self.error = error.localizedDescription }
    }
}

struct ActiveTaskRow: View {
    @Environment(\.api) private var api
    let task: AgentTask
    var open: () -> Void
    var changed: () async -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack(alignment: .firstTextBaseline) {
                StatusPill(status: task.status)
                Button(action: open) { Text(task.title).font(.headline).lineLimit(1) }.buttonStyle(.plain)
                Text(AgentUI.kindLabel(task.kind)).font(.caption).foregroundStyle(.secondary)
                Spacer()
                controls
            }
            Text(task.objective).font(.caption).foregroundStyle(.secondary).lineLimit(2)
            if let a = task.currentAction {
                Label(a, systemImage: task.status == "running" ? "arrow.triangle.2.circlepath" : "info.circle")
                    .font(.callout).lineLimit(1)
            }
            if let err = task.error, task.status == "paused" {
                Label(err, systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(Theme.warning)
            }
            HStack(spacing: Space.lg) {
                if let l = task.limits {
                    meter("Tool calls", task.toolCalls, l.maxToolCalls)
                    meter("Pages", task.pagesRead, l.maxPages)
                    meter("Minutes", task.secondsUsed / 60, l.maxMinutes)
                }
                if let plan = task.plan, !plan.isEmpty {
                    Text("Plan \(plan.filter(\.done).count)/\(plan.count) marked done").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Text("Started \(task.startedAt.map(AgentUI.when) ?? "not yet")"
                     + (task.lastActivityAt.map { " · last activity \(AgentUI.when($0))" } ?? ""))
                    .font(.caption).foregroundStyle(.tertiary)
            }
        }
        .padding(.vertical, Space.xs)
    }

    /// Real counters against the task's limits (not a guess of "percent done").
    private func meter(_ label: String, _ used: Int, _ max: Int) -> some View {
        HStack(spacing: Space.xs) {
            ProgressView(value: Double(min(used, max)), total: Double(Swift.max(max, 1))).frame(width: 50)
            Text("\(label) \(used)/\(max)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }
        .help("Used so far of this task's limit")
    }

    @ViewBuilder private var controls: some View {
        HStack(spacing: Space.sm) {
            if task.status == "paused" {
                Button { Task { await act("resume") } } label: { Image(systemName: "play.fill") }.help("Resume")
            } else if ["running", "queued", "waiting_approval"].contains(task.status) {
                Button { Task { await act("pause") } } label: { Image(systemName: "pause.fill") }.help("Pause after the current step")
            }
            Button { Task { await act("cancel") } } label: { Image(systemName: "xmark") }.help("Cancel")
            Button(action: open) { Image(systemName: "info.circle") }.help("Details")
        }
        .buttonStyle(.borderless)
    }

    private func act(_ a: String) async {
        let _: AgentTask? = try? await api?.post("/agent/tasks/\(task.id)/\(a)", [String: String]())
        await changed()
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

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack {
                Picker("", selection: $filter) { ForEach(Filter.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                Picker("Kind", selection: $kind) {
                    Text("All kinds").tag("all")
                    ForEach(["quick", "research", "discovery", "scheduled", "analysis"], id: \.self) { Text(AgentUI.kindLabel($0)).tag($0) }
                }
                .fixedSize()
                Spacer()
            }
            .padding(.horizontal, Layout.page).padding(.top, Space.md)
            List(tasks) { t in
                Button { openTask(t) } label: {
                    HStack(alignment: .top, spacing: Space.md) {
                        StatusPill(status: t.status).frame(width: 110, alignment: .leading)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(t.title).font(.body.weight(.medium)).lineLimit(1)
                            Text(t.currentAction ?? t.result ?? t.error ?? t.objective).font(.caption)
                                .foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: Space.xxs) {
                            Text(AgentUI.kindLabel(t.kind)).font(.caption)
                            Text(AgentUI.when(t.createdAt)).font(.caption).foregroundStyle(.secondary)
                            Text("\(t.toolCalls) tools · \(t.pagesRead) pages").font(.caption2).foregroundStyle(.tertiary)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            .themedScroll()
            .overlay { if tasks.isEmpty { EmptyState(icon: "tray", title: "No \(filter.rawValue.lowercased()) tasks") } }
        }
        .task(id: "\(filter)|\(kind)|\(events.dataVersion)") { await load() }
        .task {
            while !Task.isCancelled { await Poll.wait(5); if filter == .active { await load() } }
        }
    }

    private func load() async {
        var q: [String: String?] = ["limit": "100"]
        switch filter {
        case .active: q["status"] = "queued,running,waiting_approval,paused"
        case .completed: q["status"] = "completed"
        case .failed: q["status"] = "failed,canceled"
        case .all: break
        }
        if kind != "all" { q["kind"] = kind }
        if let new: [AgentTask] = try? await api?.get("/agent/tasks", query: q) { Array.update(&tasks, new) }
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
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(t?.title ?? "Task").font(.title3.weight(.semibold)).lineLimit(1)
                if let t { StatusPill(status: t.status) }
                Spacer()
                if let t { actions(t) }
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding(Space.lg)
            Divider()
            ScrollView {
                if let t { content(t) } else { ProgressView().padding(40) }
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
        if t.isActive { Button("Cancel", role: .destructive) { Task { await act("cancel") } } }
        if ["failed", "canceled", "completed"].contains(t.status) { Button("Retry") { Task { await act("retry") } } }
    }

    private func content(_ t: AgentTask) -> some View {
        VStack(alignment: .leading, spacing: Space.lg) {
            if let error { ErrorBanner(message: error) { self.error = nil } }
            section("Objective") { Text(t.objective).textSelection(.enabled) }
            HStack(spacing: Space.lg) {
                fact("Kind", AgentUI.kindLabel(t.kind))
                fact("From", t.origin == "user" ? "You" : t.origin.capitalized)
                fact("Started", t.startedAt.map(AgentUI.when) ?? "–")
                fact("Last activity", t.lastActivityAt.map(AgentUI.when) ?? "–")
                fact("Time used", AgentUI.duration(t.secondsUsed))
                if let m = t.model { fact("Model", m) }
            }
            if let l = t.limits {
                Text("Tool calls \(t.toolCalls)/\(l.maxToolCalls) · Pages \(t.pagesRead)/\(l.maxPages) · Limit \(l.maxMinutes) min")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let a = t.currentAction, t.isActive { Label(a, systemImage: "arrow.triangle.2.circlepath").font(.callout) }
            if let approvals = t.approvals?.filter({ $0.status == "pending" }), !approvals.isEmpty {
                ForEach(approvals) { a in ApprovalRow(approval: a) { await load(); events.dataChanged() } }
            }
            if let r = t.result { section(t.status == "completed" ? "Result" : "Last answer") { Text(r).textSelection(.enabled) } }
            if let e = t.error { section("Error") { Text(e).foregroundStyle(Theme.danger).textSelection(.enabled) } }
            HStack {
                if let rid = t.reportId { Button("Open Report") { openReport(rid) } }
                ForEach(t.noteIds ?? [], id: \.self) { nid in Button("Open Note") { openNote(nid) } }
            }
            if let plan = t.plan, !plan.isEmpty {
                section("Plan") {
                    ForEach(Array(plan.enumerated()), id: \.offset) { i, p in
                        Label("\(i + 1). \(p.step)", systemImage: p.done ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(p.done ? .secondary : .primary)
                    }
                    Text("Steps are marked done by the agent itself.").font(.caption2).foregroundStyle(.tertiary)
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
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                if expanded.contains(s.id) { expanded.remove(s.id) } else { expanded.insert(s.id) }
            } label: {
                HStack(spacing: Space.sm) {
                    Image(systemName: expanded.contains(s.id) ? "chevron.down" : "chevron.right").font(.caption2)
                    Text(AppTime.time(s.startedAt)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    Text(s.tool).font(.callout.monospaced())
                    StatusPill(status: s.status)
                    if let p = s.purpose { Text(p).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if expanded.contains(s.id) {
                VStack(alignment: .leading, spacing: Space.xs) {
                    if let a = s.arguments, !a.isEmpty {
                        Text("Arguments: " + JSONValue.object(a).text).font(.caption.monospaced()).textSelection(.enabled)
                    }
                    if let e = s.error { Text(e).font(.caption).foregroundStyle(Theme.danger).textSelection(.enabled) }
                    if let o = s.output { Text(o.prefix(3000)).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled) }
                }
                .padding(Space.sm)
                .background(RoundedRectangle(cornerRadius: Radius.sm).fill(Theme.surfaceSecondary))
            }
        }
    }

    private func section<C: View>(_ title: String, @ViewBuilder _ c: () -> C) -> some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary).textCase(.uppercase)
            c()
        }
    }

    private func fact(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.callout).lineLimit(1)
        }
    }

    private func load() async {
        do { t = try await api?.get("/agent/tasks/\(taskId)") } catch { self.error = error.localizedDescription }
    }

    private func act(_ a: String) async {
        do {
            let n: AgentTask = try await api!.post("/agent/tasks/\(taskId)/\(a)", [String: String]())
            events.dataChanged()
            if a == "retry" { dismiss(); _ = n } else { await load() }
        } catch { self.error = error.localizedDescription }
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
                      systemImage: "repeat").font(.caption).foregroundStyle(.secondary)
            }
            if guess == "conversation" {
                Label("This looks like a quick question; the agent will just answer it. The AI Assistant chat works too.",
                      systemImage: "bubble.left").font(.caption).foregroundStyle(.secondary)
            }
            Text("The agent follows your permissions in Settings → Agent. Anything that needs approval waits in Overview (and Telegram, if on).")
                .font(.caption).foregroundStyle(.secondary)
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
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Search

private struct AgentSearchView: View {
    let results: AgentSearchResults
    var openTask: (AgentTask) -> Void
    var openReport: (Int) -> Void
    var openNote: (Int) -> Void

    var body: some View {
        List {
            if results.tasks.isEmpty && results.notes.isEmpty && results.reports.isEmpty && results.journal.isEmpty
                && results.discoveries.isEmpty {
                Text("Nothing found.").foregroundStyle(.secondary)
            }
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
                            Text(AgentUI.when(e.at)).font(.caption).foregroundStyle(.secondary).frame(width: 120, alignment: .leading)
                            Text(e.action).lineLimit(1)
                        }
                    }
                }
            }
        }
        .themedScroll()
    }
}
