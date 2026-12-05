import AppKit
import SwiftUI

// MARK: - Research notes

struct AgentNotesTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Binding var selected: Int?
    @State private var notes: [AgentNote] = []
    @State private var query = ""
    @State private var category = ""
    @State private var note: AgentNote?
    @State private var editing = false
    @State private var creating = false
    @State private var revisions: [NoteRevision] = []
    @State private var showHistory = false
    @State private var deleting: AgentNote?

    var body: some View {
        HSplitView {
            VStack(spacing: Space.sm) {
                HStack(spacing: Space.xs) {
                    SearchField(prompt: "Search notes", text: $query)
                    IconButton(icon: "square.and.pencil", help: "New note") { creating = true }
                }
                Picker("Category", selection: $category) {
                    Text("All categories").tag("")
                    ForEach(Array(Set(notes.compactMap(\.category))).sorted(), id: \.self) { Text($0).tag($0) }
                }
                .labelsHidden()
                List(notes) { n in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(n.title).font(.body.weight(.medium)).lineLimit(2)
                        Text([n.topic, n.category].compactMap { $0 }.joined(separator: " · ") + " · " + AppTime.date(n.updatedAt))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .selectableRow(selected == n.id) { selected = n.id }
                }
                .themedScroll()
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.md)
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)
            Group {
                if let note { detail(note) } else {
                    EmptyState(icon: "note.text", title: "No note selected", message: "The agent writes research notes as it works; you can add your own too.")
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: "\(query)|\(category)|\(events.dataVersion)") {
            var q: [String: String?] = ["q": query]
            if !category.isEmpty { q["category"] = category }
            notes = (try? await api?.get("/agent/notes", query: q)) ?? []
            if selected == nil { selected = notes.first?.id }
        }
        .task(id: selected) { await loadNote() }
        .sheet(isPresented: $editing) { if let note { NoteEditor(note: note) { await loadNote(); events.dataChanged() } } }
        .sheet(isPresented: $creating) { NoteEditor(note: nil) { events.dataChanged() } }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }, message: "The note and its history are deleted.") { n in
            Task { try? await api?.delete("/agent/notes/\(n.id)"); selected = nil; note = nil; events.dataChanged() }
        }
    }

    private func loadNote() async {
        guard let id = selected else { note = nil; return }
        note = try? await api?.get("/agent/notes/\(id)")
    }

    private func detail(_ n: AgentNote) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text(n.title).font(.title2.weight(.semibold)).textSelection(.enabled)
                        Text("Created \(AgentUI.when(n.createdAt)) · Updated \(AgentUI.when(n.updatedAt))"
                             + (n.revisions.map { $0 > 0 ? " · \($0) earlier version\($0 == 1 ? "" : "s")" : "" } ?? ""))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if (n.revisions ?? 0) > 0 {
                        Button("History") { Task { revisions = (try? await api?.get("/agent/notes/\(n.id)/revisions")) ?? []; showHistory = true } }
                            .popover(isPresented: $showHistory) { history }
                    }
                    Button("Edit") { editing = true }
                    IconButton(icon: "trash", help: "Delete note", role: .destructive) { deleting = n }
                }
                HStack(spacing: Space.sm) {
                    if let t = n.topic { chip(t, "tag") }
                    if let c = n.category { chip(c, "folder") }
                    if let p = n.project { chip(p, "briefcase") }
                }
                block("Objective", n.objective)
                block("Summary", n.summary)
                block("Findings", n.findings, markdown: true)
                block("Conclusions", n.conclusions)
                if let s = n.sources, !s.isEmpty {
                    header("Sources and citations")
                    SourceLinks(sources: s)
                }
                if !n.relatedTopics.isEmpty {
                    header("Related topics")
                    Text(n.relatedTopics.joined(separator: " · ")).font(.callout)
                }
                if let f = n.followUps, !f.isEmpty {
                    header("Follow-up investigations")
                    ForEach(f, id: \.self) { Label($0, systemImage: "arrow.turn.down.right").font(.callout) }
                }
                if !n.linkedNoteIds.isEmpty {
                    header("Linked notes")
                    HStack { ForEach(n.linkedNoteIds, id: \.self) { id in Button("Note \(id)") { selected = id }.buttonStyle(.link) } }
                }
            }
            .padding(Layout.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var history: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.md) {
                Text("Earlier versions").font(.headline)
                ForEach(revisions) { r in
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text("\(AgentUI.when(r.at)) · changed by \(r.by == "user" ? "you" : "the agent")").font(.caption.weight(.semibold))
                        Text((r.snapshot["summary"]?.text ?? "") + "\n" + ReplyParts.plainText(r.snapshot["findings"]?.text ?? "").prefix(600))
                            .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                    Divider()
                }
            }
            .padding()
        }
        .frame(width: 420, height: 380)
    }

    private func chip(_ t: String, _ icon: String) -> some View {
        Label(t, systemImage: icon).font(.caption).padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
            .background(Capsule().fill(Theme.surfaceSecondary))
    }

    private func header(_ t: String) -> some View {
        Text(t).font(.caption.weight(.semibold)).foregroundStyle(.secondary).textCase(.uppercase)
    }

    @ViewBuilder private func block(_ title: String, _ text: String?, markdown: Bool = false) -> some View {
        if let text, !text.isEmpty {
            VStack(alignment: .leading, spacing: Space.xs) {
                header(title)
                if markdown && ReplyParts.hasUI(text) {
                    ReplyView(text: text)
                } else if markdown, let a = try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)) {
                    Text(a).textSelection(.enabled)
                } else {
                    Text(text).textSelection(.enabled)
                }
            }
        }
    }
}

private struct NoteEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let note: AgentNote?
    var saved: () async -> Void
    @State private var title = ""
    @State private var topic = ""
    @State private var category = ""
    @State private var objective = ""
    @State private var summary = ""
    @State private var findings = ""
    @State private var conclusions = ""
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Title", text: $title)
            TextField("Topic", text: $topic)
            TextField("Category", text: $category)
            TextField("Research objective", text: $objective, axis: .vertical).lineLimit(1...3)
            TextField("Summary", text: $summary, axis: .vertical).lineLimit(2...6)
            TextField("Findings", text: $findings, axis: .vertical).lineLimit(4...14)
            TextField("Conclusions", text: $conclusions, axis: .vertical).lineLimit(2...6)
            if note != nil {
                Text("The current version is kept in the note's history.").font(.caption).foregroundStyle(.secondary)
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .sheetTitle(note == nil ? "New Research Note" : "Edit Note")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }.disabled(title.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .onAppear {
            guard let n = note else { return }
            title = n.title; topic = n.topic ?? ""; category = n.category ?? ""; objective = n.objective ?? ""
            summary = n.summary ?? ""; findings = n.findings ?? ""; conclusions = n.conclusions ?? ""
        }
    }

    private func save() async {
        guard let api else { return }
        func v(_ s: String) -> String? { s.isEmpty ? nil : s }
        struct Body: Encodable {
            let title: String; let topic: String?; let category: String?; let objective: String?
            let summary: String?; let findings: String?; let conclusions: String?
        }
        let b = Body(title: title, topic: v(topic), category: v(category), objective: v(objective), summary: v(summary),
                     findings: v(findings), conclusions: v(conclusions))
        do {
            if let note {
                let _: AgentNote = try await api.patch("/agent/notes/\(note.id)", b)
            } else {
                let _: AgentNote = try await api.post("/agent/notes", b)
            }
            await saved()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Reports

struct AgentReportsTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Binding var selected: Int?
    @State private var reports: [AgentReport] = []
    @State private var report: AgentReport?
    @State private var kind = ""
    @State private var deleting: AgentReport?

    var body: some View {
        HSplitView {
            VStack(spacing: Space.sm) {
                Picker("Kind", selection: $kind) {
                    Text("All reports").tag("")
                    Text("Task reports").tag("task")
                    Text("Discovery digests").tag("discovery_digest")
                    Text("Weekly reports").tag("weekly")
                }
                .labelsHidden()
                List(reports) { r in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(r.title).font(.body.weight(.medium)).lineLimit(2)
                        Text(AgentUI.when(r.createdAt) + (r.outcome.map { " · \($0.prefix(60))" } ?? ""))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                    .selectableRow(selected == r.id) { selected = r.id }
                }
                .themedScroll()
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.md)
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)
            Group {
                if let report { detail(report) } else {
                    EmptyState(icon: "doc.text.magnifyingglass", title: "No report selected", message: "Reports are written automatically after substantial tasks.")
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: "\(kind)|\(events.dataVersion)") {
            reports = (try? await api?.get("/agent/reports", query: kind.isEmpty ? [:] : ["kind": kind])) ?? []
            if selected == nil { selected = reports.first?.id }
        }
        .task(id: selected) {
            guard let id = selected else { report = nil; return }
            report = try? await api?.get("/agent/reports/\(id)")
        }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }, message: "The task and its journal stay.") { r in
            Task { try? await api?.delete("/agent/reports/\(r.id)"); selected = nil; events.dataChanged() }
        }
    }

    private func detail(_ r: AgentReport) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                HStack {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text(r.title).font(.title2.weight(.semibold)).textSelection(.enabled)
                        Text(AgentUI.when(r.createdAt)).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Copy") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(markdown(r), forType: .string)
                    }
                    IconButton(icon: "trash", help: "Delete report", role: .destructive) { deleting = r }
                }
                part("1. Objective", r.objective)
                if let p = r.plan, !p.isEmpty {
                    part("2. Plan", p.enumerated().map { "\($0.offset + 1). \($0.element.step)" }.joined(separator: "\n"))
                }
                if let a = r.actions, !a.isEmpty {
                    sectionTitle("3. Actions performed (from the recorded steps)")
                    ForEach(Array(a.enumerated()), id: \.offset) { _, x in
                        HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                            StatusPill(status: x.status ?? "ok")
                            Text(x.tool ?? "").font(.caption.monospaced())
                            Text(x.purpose ?? x.summary ?? "").font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                    }
                }
                if let s = r.sources, !s.isEmpty {
                    sectionTitle("4. Sources")
                    SourceLinks(sources: s)
                }
                if let f = r.findings, ReplyParts.hasUI(f) {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        sectionTitle("5. Findings")
                        ReplyView(text: f)
                    }
                } else {
                    part("5. Findings", r.findings)
                }
                part("6. Outcome", r.outcome)
                if let e = r.errors, !e.isEmpty { part("7. Errors and limitations", e.map { "• \($0)" }.joined(separator: "\n")) }
                if let n = r.nextSteps, !n.isEmpty { part("8. Next steps", n.map { "• \($0)" }.joined(separator: "\n")) }
                Text("Actions, sources and errors come from what the agent actually did; findings and outcome are its own words.")
                    .font(.caption2).foregroundStyle(.tertiary)
            }
            .padding(Layout.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func sectionTitle(_ t: String) -> some View {
        Text(t).font(.caption.weight(.semibold)).foregroundStyle(.secondary).textCase(.uppercase)
    }

    @ViewBuilder private func part(_ title: String, _ text: String?) -> some View {
        if let text, !text.isEmpty {
            VStack(alignment: .leading, spacing: Space.xs) {
                sectionTitle(title)
                Text((try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
                     ?? AttributedString(text)).textSelection(.enabled)
            }
        }
    }

    private func markdown(_ r: AgentReport) -> String {
        var out = ["# \(r.title)", ""]
        if let o = r.objective { out += ["## Objective", o, ""] }
        if let f = r.findings { out += ["## Findings", ReplyParts.plainText(f), ""] }
        if let o = r.outcome { out += ["## Outcome", o, ""] }
        if let s = r.sources, !s.isEmpty { out += ["## Sources"] + s.map { "- [\($0.title ?? $0.url ?? "")](\($0.url ?? ""))" } + [""] }
        if let n = r.nextSteps, !n.isEmpty { out += ["## Next steps"] + n.map { "- \($0)" } }
        return out.joined(separator: "\n")
    }
}

// MARK: - Discoveries

struct AgentDiscoveriesTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var items: [AgentDiscovery] = []
    @State private var onlySaved = false
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Layout.gap) {
                HStack {
                    Toggle("Saved only", isOn: $onlySaved).toggleStyle(.switch).controlSize(.small)
                    Spacer()
                    Text("Only discoveries scoring above your threshold are kept (Settings → Agent → Discovery).")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if items.isEmpty {
                    EmptyState(icon: "sparkle.magnifyingglass", title: "No discoveries yet", message: "The agent explores your interests on its schedule (needs the AI running).")
                        .padding(.top, Space.xxl)
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 380), spacing: Layout.gap, alignment: .top)], spacing: Layout.gap) {
                    ForEach(items) { d in card(d) }
                }
            }
            .padding(Layout.page)
        }
        .task(id: "\(onlySaved)|\(events.dataVersion)") {
            items = (try? await api?.get("/agent/discoveries", query: onlySaved ? ["saved": "true"] : [:])) ?? []
        }
    }

    private func card(_ d: AgentDiscovery) -> some View {
        Card(fillHeight: true) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(d.topic).font(.headline)
                    Text([d.interest, AppTime.date(d.createdAt, year: true)].compactMap { $0 }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Text("\(d.score)/10").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    .help("The agent's own quality/relevance score")
            }
            Text(d.description).font(.callout).fixedSize(horizontal: false, vertical: true)
            if let w = d.why { Label(w, systemImage: "lightbulb").font(.caption).foregroundStyle(.secondary) }
            if !d.relatedTopics.isEmpty {
                Text("Related: " + d.relatedTopics.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
            }
            SourceLinks(sources: d.sources)
            Spacer(minLength: 0)
            HStack {
                Button { Task { await patch(d, saved: !d.saved) } } label: {
                    Label(d.saved ? "Saved" : "Save", systemImage: d.saved ? "bookmark.fill" : "bookmark")
                }
                if d.deeperTaskId == nil {
                    Button { Task { await deeper(d) } } label: { Label("Research deeper", systemImage: "magnifyingglass") }
                } else {
                    Label("Deeper research started", systemImage: "checkmark").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button { Task { await patch(d, dismissed: true) } } label: { Image(systemName: "xmark") }
                    .buttonStyle(.borderless).help("Not interested")
            }
        }
    }

    private func patch(_ d: AgentDiscovery, saved: Bool? = nil, dismissed: Bool? = nil) async {
        struct Body: Encodable { let saved: Bool?; let dismissed: Bool? }
        let _: AgentDiscovery? = try? await api?.patch("/agent/discoveries/\(d.id)", Body(saved: saved, dismissed: dismissed))
        events.dataChanged()
    }

    private func deeper(_ d: AgentDiscovery) async {
        do {
            let _: AgentTask = try await api!.post("/agent/discoveries/\(d.id)/research", [String: String]())
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Memory

struct AgentMemoryTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var list: AgentMemoryList?
    @State private var category = ""
    @State private var query = ""
    @State private var editing: AgentMemory?
    @State private var adding = false
    @State private var deleting: AgentMemory?

    static let order = ["preference", "objective", "project", "research", "knowledge", "decision", "agent_task", "observation"]

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack {
                Picker("Category", selection: $category) {
                    Text("All").tag("")
                    ForEach(Self.order, id: \.self) { Text(label($0)).tag($0) }
                }
                .labelsHidden().fixedSize()
                TextField("Search memory", text: $query).textFieldStyle(.roundedBorder).frame(width: 220)
                Spacer()
                Button { adding = true } label: { Label("Add Memory", systemImage: "plus") }
            }
            .padding(.horizontal, Layout.page).padding(.top, Space.md)
            List {
                ForEach(list?.items ?? []) { m in
                    HStack(alignment: .top, spacing: Space.md) {
                        Text(label(m.category)).font(.caption).foregroundStyle(.secondary).frame(width: 120, alignment: .leading)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(m.content).textSelection(.enabled)
                            Text([m.source.map { "from \($0)" }, "used \(m.useCount)×",
                                  "updated \(AppTime.date(m.updatedAt))"].compactMap { $0 }.joined(separator: " · "))
                                .font(.caption2).foregroundStyle(.tertiary)
                        }
                        Spacer()
                        HStack(spacing: 1) {
                            ForEach(1...5, id: \.self) { i in
                                Image(systemName: i <= m.importance ? "star.fill" : "star").font(.caption2)
                                    .foregroundStyle(i <= m.importance ? Theme.warning : Theme.textMuted)
                            }
                        }
                        .help("Importance")
                        IconButton(icon: "pencil", help: "Edit memory") { editing = m }
                        IconButton(icon: "trash", help: "Delete memory", role: .destructive) { deleting = m }
                    }
                    .padding(.vertical, Space.xs)
                }
            }
            .themedScroll()
            .overlay {
                if list?.items.isEmpty == true {
                    EmptyState(icon: "brain", title: "Nothing remembered yet", message: "The agent saves only lasting facts, decisions and findings — not every message.")
                }
            }
        }
        .task(id: "\(category)|\(query)|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { m in MemoryEditor(memory: m) { await load() } }
        .sheet(isPresented: $adding) { MemoryEditor(memory: nil) { await load() } }
        .confirmDelete($deleting, title: { _ in "Forget this?" }, message: "The agent and the assistant won't use it any more.") { m in
            Task { try? await api?.delete("/agent/memory/\(m.id)"); await load() }
        }
    }

    private func label(_ c: String) -> String {
        guard let cats = list?.categories else { return c.capitalized }
        let camel = c.split(separator: "_").enumerated().map { $0.offset == 0 ? String($0.element) : $0.element.capitalized }.joined()
        return cats[c] ?? cats[camel] ?? c.capitalized
    }

    private func load() async {
        var q: [String: String?] = ["q": query]
        if !category.isEmpty { q["category"] = category }
        list = try? await api?.get("/agent/memory", query: q)
    }
}

private struct MemoryEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let memory: AgentMemory?
    var saved: () async -> Void
    @State private var content = ""
    @State private var category = "knowledge"
    @State private var importance = 3
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Memory", text: $content, axis: .vertical).lineLimit(2...6)
            Picker("Category", selection: $category) {
                ForEach(AgentMemoryTab.order, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ").capitalized).tag($0) }
            }
            Stepper("Importance: \(importance) of 5", value: $importance, in: 1...5)
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(memory == nil ? "Add Memory" : "Edit Memory")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }.disabled(content.trimmingCharacters(in: .whitespaces).count < 3)
            }
        }
        .onAppear {
            if let m = memory { content = m.content; category = m.category; importance = m.importance }
        }
    }

    private func save() async {
        guard let api else { return }
        struct Body: Encodable { let content: String; let category: String; let importance: Int }
        let b = Body(content: content, category: category, importance: importance)
        do {
            if let memory {
                let _: AgentMemory = try await api.patch("/agent/memory/\(memory.id)", b)
            } else {
                let _: AgentMemory = try await api.post("/agent/memory", b)
            }
            await saved()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
