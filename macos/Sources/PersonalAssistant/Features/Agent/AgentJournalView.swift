import SwiftUI

/// The journal: every meaningful action the agent took, with real timestamps and real outcomes.
/// Timeline = one day, in order, expandable. List = filter by date range, category, status, task, project, text.
struct AgentJournalTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openTask: (Int) -> Void

    enum Mode: String, CaseIterable { case timeline = "Timeline", list = "List" }
    @AppStorage("agentJournalMode") private var mode: Mode = .timeline
    @State private var day = Date()
    @State private var category = ""
    @State private var status = ""
    @State private var project = ""
    @State private var text = ""
    @State private var from = Calendar.current.date(byAdding: .day, value: -7, to: .now)!
    @State private var to = Date()
    @State private var categories: [String] = []
    @State private var projects: [String] = []
    @State private var entries: [JournalEntry] = []
    @State private var expanded: Set<Int> = []
    @State private var deleting: JournalEntry?
    @State private var loaded = false
    @State private var error: String?

    private var filtered: Bool { !category.isEmpty || !status.isEmpty || !project.isEmpty || !text.isEmpty }

    var body: some View {
        VStack(spacing: 0) {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack(spacing: Space.md) {
                Picker("View", selection: $mode) { ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                if mode == .timeline {
                    IconButton(icon: "chevron.left", help: "Previous day") { shift(-1) }
                    DatePicker("Day", selection: $day, displayedComponents: .date).labelsHidden().fixedSize()
                    IconButton(icon: "chevron.right", help: "Next day") { shift(1) }
                        .disabled(AppTime.calendar.isDateInToday(day))
                    Button("Today") { day = .now }.disabled(AppTime.calendar.isDateInToday(day))
                } else {
                    DatePicker("From", selection: $from, displayedComponents: .date).fixedSize()
                    DatePicker("to", selection: $to, displayedComponents: .date).fixedSize()
                }
                Spacer()
            }
            // Pickers show their choice ("All categories"), so their labels stay hidden on screen; VoiceOver still
            // reads them. That keeps the row inside a narrow (960 pt) window.
            HStack(spacing: Space.md) {
                Picker("Category", selection: $category) {
                    Text("All categories").tag("")
                    ForEach(categories, id: \.self) { Text($0.capitalized).tag($0) }
                }
                .labelsHidden().fixedSize()
                Picker("Status", selection: $status) {
                    Text("Any status").tag("")
                    ForEach(["completed", "in_progress", "failed", "canceled", "awaiting_approval", "attempted"], id: \.self) {
                        Text(AgentUI.statusLabel($0)).tag($0)
                    }
                }
                .labelsHidden().fixedSize()
                if !projects.isEmpty {
                    Picker("Project", selection: $project) {
                        Text("All projects").tag("")
                        ForEach(projects, id: \.self) { Text($0).tag($0) }
                    }
                    .labelsHidden().fixedSize()
                }
                SearchField(prompt: "Filter entries", text: $text).frame(minWidth: 120, maxWidth: 200)
                Spacer()
                if loaded { Text(AgentUI.count(entries.count, "entry")).font(.captionText).foregroundStyle(.secondary) }
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
            }
        }
        .padding(.horizontal, Layout.page).padding(.top, Space.md)
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if !loaded {
                    if error == nil { LoadingState() }
                } else if entries.isEmpty {
                    EmptyState(icon: "book.closed", title: "No agent activity",
                               message: filtered ? "Nothing matches these filters."
                                   : mode == .timeline ? "Nothing was recorded on this day." : "Nothing was recorded in these dates.")
                }
                ForEach(Array(entries.enumerated()), id: \.element.id) { i, e in
                    if mode == .list, i == 0 || !AppTime.calendar.isDate(e.at, inSameDayAs: entries[i - 1].at) {
                        Text(AppTime.longDate(e.at)).font(.label).padding(.top, i == 0 ? 0 : Space.lg)
                            .padding(.bottom, Space.xs)
                            .accessibilityAddTraits(.isHeader)
                    }
                    row(e, last: i == entries.count - 1)
                }
            }
            .padding(Layout.page)
        }
        }
        .task(id: "\(mode)|\(DayString.from(day))|\(category)|\(status)|\(project)|\(text)|\(DayString.from(from))|\(DayString.from(to))|\(events.dataVersion)") {
            try? await Task.sleep(for: .milliseconds(text.isEmpty ? 0 : 300))
            await load()
        }
        .task {
            categories = (try? await api?.get("/agent/journal/categories")) ?? []
            projects = (try? await api?.get("/agent/projects")) ?? []
        }
        .confirmDelete($deleting, title: { _ in "Delete this journal entry?" },
                       message: "It’s removed from the journal permanently. The task and its report aren’t affected.") { e in
            Task { await delete(e) }
        }
    }

    private func row(_ e: JournalEntry, last: Bool) -> some View {
        let open = expanded.contains(e.id)
        return HStack(alignment: .top, spacing: Space.md) {
            Text(AppTime.time(e.at)).font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 64, alignment: .trailing).padding(.top, Space.xs)
            VStack(spacing: 0) {
                ZStack {
                    Circle().fill(AgentUI.statusColor(e.status).opacity(0.2)).frame(width: 22, height: 22)
                    Image(systemName: AgentUI.categoryIcon(e.category)).font(.system(size: IconSize.small, weight: .semibold))
                        .foregroundStyle(AgentUI.statusColor(e.status))
                }
                if !last { Rectangle().fill(Theme.border).frame(width: 1).frame(maxHeight: .infinity) }
            }
            .accessibilityHidden(true)  // decoration: the status is in the pill, the category in the line below
            VStack(alignment: .leading, spacing: Space.xs) {
                Button {
                    if open { expanded.remove(e.id) } else { expanded.insert(e.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Text(e.action).font(.secondaryText.weight(.medium)).multilineTextAlignment(.leading)
                        StatusPill(status: e.status)
                        Spacer(minLength: 0)
                        Image(systemName: open ? "chevron.up" : "chevron.down")
                            .font(.smallText).foregroundStyle(Theme.textMuted).accessibilityHidden(true)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityValue(open ? "Expanded" : "Collapsed")
                HStack(spacing: Space.sm) {
                    Text(e.category.capitalized)
                    if let t = e.taskTitle { Text("·").accessibilityHidden(true); Text(t).lineLimit(1) }
                }
                .font(.captionText).foregroundStyle(.secondary)
                if let o = e.outcome, !open {
                    Text(o).font(.captionText).foregroundStyle(.secondary).lineLimit(1)
                }
                if open { details(e) }
            }
            .padding(.bottom, Space.lg)
        }
        .contextMenu {
            if let tid = e.taskId { Button("Open Task") { openTask(tid) } }
            Button("Delete Entry…", role: .destructive) { deleting = e }
        }
    }

    private func details(_ e: JournalEntry) -> some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Text("\(AppTime.longDate(e.at)) at \(AppTime.time(e.at))").font(.captionText).foregroundStyle(.secondary)
            field("Purpose", e.purpose)
            field("Outcome", e.outcome)
            field("Details", e.details)
            if !e.sources.isEmpty {
                Text("Sources").font(.overline).foregroundStyle(.secondary)
                SourceLinks(sources: e.sources)
            }
            // The context menu's actions, also here for the keyboard and VoiceOver.
            HStack(spacing: Space.lg) {
                if let tid = e.taskId { Button("Open Task") { openTask(tid) }.tertiaryAction() }
                Button("Delete Entry…", role: .destructive) { deleting = e }.buttonStyle(.borderless)
            }
            .font(.captionText)
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .insetBackground()
    }

    @ViewBuilder private func field(_ label: String, _ value: String?) -> some View {
        if let value, !value.isEmpty {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(label).font(.overline).foregroundStyle(.secondary)
                Text(value).font(.secondaryText).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func shift(_ d: Int) {
        day = AppTime.calendar.date(byAdding: .day, value: d, to: day) ?? day
    }

    private func delete(_ e: JournalEntry) async {
        guard let api else { return }
        do {
            try await api.delete("/agent/journal/\(e.id)")
            await load()
        } catch {
            self.error = "Couldn’t delete the journal entry. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func load() async {
        guard let api else { return }
        var q: [String: String?] = ["limit": "500"]
        if mode == .timeline {
            q["day"] = DayString.from(day)
        } else {
            q["start"] = AppTime.isoWithOffset(AppTime.calendar.startOfDay(for: from))
            q["end"] = AppTime.isoWithOffset(AppTime.calendar.date(byAdding: .day, value: 1,
                                                                    to: AppTime.calendar.startOfDay(for: to))!)
        }
        if !category.isEmpty { q["category"] = category }
        if !status.isEmpty { q["status"] = status }
        if !project.isEmpty { q["project"] = project }
        if !text.isEmpty { q["q"] = text }
        do {
            entries = try await api.get("/agent/journal", query: q)
            loaded = true
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load the journal. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
