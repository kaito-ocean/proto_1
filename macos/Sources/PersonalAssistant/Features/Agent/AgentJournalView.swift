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

    var body: some View {
        VStack(spacing: 0) {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                Picker("", selection: $mode) { ForEach(Mode.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                if mode == .timeline {
                    Button { shift(-1) } label: { Image(systemName: "chevron.left") }.buttonStyle(.borderless)
                    DatePicker("", selection: $day, displayedComponents: .date).labelsHidden().fixedSize()
                    Button { shift(1) } label: { Image(systemName: "chevron.right") }.buttonStyle(.borderless)
                        .disabled(AppTime.calendar.isDateInToday(day))
                    Button("Today") { day = .now }.disabled(AppTime.calendar.isDateInToday(day))
                } else {
                    DatePicker("From", selection: $from, displayedComponents: .date).fixedSize()
                    DatePicker("to", selection: $to, displayedComponents: .date).fixedSize()
                }
                Spacer()
            }
            HStack(spacing: 10) {
                Picker("Category", selection: $category) {
                    Text("All categories").tag("")
                    ForEach(categories, id: \.self) { Text($0.capitalized).tag($0) }
                }
                .fixedSize()
                Picker("Status", selection: $status) {
                    Text("Any status").tag("")
                    ForEach(["completed", "in_progress", "failed", "canceled", "awaiting_approval", "attempted"], id: \.self) {
                        Text(AgentUI.statusLabel($0)).tag($0)
                    }
                }
                .fixedSize()
                if !projects.isEmpty {
                    Picker("Project", selection: $project) {
                        Text("All projects").tag("")
                        ForEach(projects, id: \.self) { Text($0).tag($0) }
                    }
                    .fixedSize()
                }
                TextField("Filter text", text: $text).textFieldStyle(.roundedBorder).frame(width: 180)
                Spacer()
                Text("\(entries.count) entries").font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, Layout.page).padding(.top, 10)
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                if entries.isEmpty {
                    ContentUnavailableView("No agent activity", systemImage: "book.closed",
                                           description: Text(mode == .timeline ? "Nothing was recorded on this day."
                                                             : "Nothing matches these filters."))
                        .padding(.top, 40)
                }
                ForEach(Array(entries.enumerated()), id: \.element.id) { i, e in
                    if mode == .list, i == 0 || !AppTime.calendar.isDate(e.at, inSameDayAs: entries[i - 1].at) {
                        Text(AppTime.longDate(e.at)).font(.subheadline.weight(.semibold)).padding(.top, i == 0 ? 0 : 14)
                            .padding(.bottom, 4)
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
                       message: "It's removed from the journal permanently. The task and its report aren't affected.") { e in
            Task { try? await api?.delete("/agent/journal/\(e.id)"); await load() }
        }
    }

    private func row(_ e: JournalEntry, last: Bool) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(AppTime.time(e.at)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                .frame(width: 64, alignment: .trailing).padding(.top, 3)
            VStack(spacing: 0) {
                ZStack {
                    Circle().fill(AgentUI.statusColor(e.status).opacity(0.2)).frame(width: 22, height: 22)
                    Image(systemName: AgentUI.categoryIcon(e.category)).font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(AgentUI.statusColor(e.status))
                }
                if !last { Rectangle().fill(Color.primary.opacity(0.12)).frame(width: 1.5).frame(maxHeight: .infinity) }
            }
            VStack(alignment: .leading, spacing: 4) {
                Button {
                    if expanded.contains(e.id) { expanded.remove(e.id) } else { expanded.insert(e.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(e.action).font(.callout.weight(.medium)).multilineTextAlignment(.leading)
                        StatusPill(status: e.status)
                        Spacer(minLength: 0)
                        Image(systemName: expanded.contains(e.id) ? "chevron.up" : "chevron.down")
                            .font(.caption2).foregroundStyle(.tertiary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                HStack(spacing: 6) {
                    Text(e.category.capitalized)
                    if let t = e.taskTitle { Text("·"); Text(t).lineLimit(1) }
                }
                .font(.caption).foregroundStyle(.secondary)
                if let o = e.outcome, !expanded.contains(e.id) {
                    Text(o).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
                if expanded.contains(e.id) { details(e) }
            }
            .padding(.bottom, 14)
        }
        .contextMenu {
            if let tid = e.taskId { Button("Open Task") { openTask(tid) } }
            Button("Delete Entry…", role: .destructive) { deleting = e }
        }
    }

    private func details(_ e: JournalEntry) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("\(AppTime.longDate(e.at)) at \(AppTime.time(e.at))").font(.caption).foregroundStyle(.secondary)
            field("Purpose", e.purpose)
            field("Outcome", e.outcome)
            field("Details", e.details)
            if !e.sources.isEmpty {
                Text("Sources").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                SourceLinks(sources: e.sources)
            }
            if let tid = e.taskId { Button("Open task") { openTask(tid) }.buttonStyle(.link).font(.caption) }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Layout.smallRadius).fill(Color.primary.opacity(0.04)))
    }

    @ViewBuilder private func field(_ label: String, _ value: String?) -> some View {
        if let value, !value.isEmpty {
            VStack(alignment: .leading, spacing: 1) {
                Text(label).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                Text(value).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func shift(_ d: Int) {
        day = AppTime.calendar.date(byAdding: .day, value: d, to: day) ?? day
    }

    private func load() async {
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
        entries = (try? await api?.get("/agent/journal", query: q)) ?? []
    }
}
