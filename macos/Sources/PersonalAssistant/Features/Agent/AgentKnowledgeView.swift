import AppKit
import SwiftUI

// MARK: - Research notes

struct AgentNotesTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Binding var selected: Int?
    @State private var notes: [AgentNote] = []
    @State private var loaded = false
    @State private var query = ""
    @State private var category = ""
    @State private var note: AgentNote?
    @State private var editing = false
    @State private var creating = false
    @State private var revisions: [NoteRevision] = []
    @State private var showHistory = false
    @State private var deleting: AgentNote?
    @State private var listError: String?
    @State private var noteError: String?
    @State private var error: String?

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
                if let listError {
                    ErrorBanner(message: listError, onDismiss: { self.listError = nil }, onRetry: { Task { await loadList() } })
                }
                List(notes) { n in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(n.title).font(.rowTitle).lineLimit(2)
                        Text(([n.topic, n.category].compactMap { $0 } + [AppTime.date(n.updatedAt)]).joined(separator: " · "))
                            .font(.captionText).foregroundStyle(.secondary)
                    }
                    .selectableRow(selected == n.id) { selected = n.id }
                }
                .themedScroll()
                .overlay {
                    if !loaded {
                        if listError == nil { LoadingState() }
                    } else if notes.isEmpty {
                        EmptyState(icon: "note.text", title: query.isEmpty ? "No research notes yet" : "No notes match “\(query)”",
                                   message: query.isEmpty ? nil : "Try other words, or clear the search.")
                    }
                }
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.md)
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)
            Group {
                if let note {
                    detail(note)
                } else if let noteError {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t open this note", message: noteError,
                               actionTitle: "Try Again") { Task { await loadNote() } }
                } else if selected != nil {
                    LoadingState()
                } else {
                    EmptyState(icon: "note.text", title: "No note selected",
                               message: "The agent writes research notes as it works; you can add your own too.",
                               actionTitle: "New Note") { creating = true }
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: "\(query)|\(category)|\(events.dataVersion)") { await loadList() }
        .task(id: selected) { await loadNote() }
        .sheet(isPresented: $editing) { if let note { NoteEditor(note: note) { await loadNote(); events.dataChanged() } } }
        .sheet(isPresented: $creating) { NoteEditor(note: nil) { events.dataChanged() } }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }, message: "The note and its history are deleted.") { n in
            Task { await delete(n) }
        }
    }

    private func loadList() async {
        guard let api else { return }
        var q: [String: String?] = ["q": query]
        if !category.isEmpty { q["category"] = category }
        do {
            notes = try await api.get("/agent/notes", query: q)
            loaded = true
            listError = nil
            if selected == nil { selected = notes.first?.id }
        } catch is CancellationError {
        } catch {
            listError = "Couldn’t load the research notes. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func loadNote() async {
        guard let id = selected else { note = nil; noteError = nil; return }
        guard let api else { return }
        if note?.id != id { note = nil }
        do {
            note = try await api.get("/agent/notes/\(id)")
            noteError = nil
        } catch is CancellationError {
        } catch {
            noteError = "Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete(_ n: AgentNote) async {
        guard let api else { return }
        do {
            try await api.delete("/agent/notes/\(n.id)")
            selected = nil; note = nil
            events.dataChanged()
        } catch {
            self.error = "Couldn’t delete “\(n.title)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func openHistory(_ n: AgentNote) async {
        guard let api else { return }
        do {
            revisions = try await api.get("/agent/notes/\(n.id)/revisions")
            showHistory = true
        } catch {
            self.error = "Couldn’t load this note’s history. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func detail(_ n: AgentNote) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text(n.title).font(.pageTitle).textSelection(.enabled).accessibilityAddTraits(.isHeader)
                        Text("Created \(AgentUI.when(n.createdAt)) · Updated \(AgentUI.when(n.updatedAt))"
                             + (n.revisions.map { $0 > 0 ? " · \(AgentUI.count($0, "earlier version"))" : "" } ?? ""))
                            .font(.captionText).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if (n.revisions ?? 0) > 0 {
                        Button("History") { Task { await openHistory(n) } }
                            .popover(isPresented: $showHistory) { history }
                    }
                    Button("Edit") { editing = true }
                    IconButton(icon: "trash", help: "Delete note", role: .destructive) { deleting = n }
                }
                HStack(spacing: Space.sm) {
                    if let t = n.topic { chip(t, "tag", "Topic") }
                    if let c = n.category { chip(c, "folder", "Category") }
                    if let p = n.project { chip(p, "briefcase", "Project") }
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
                    Text(n.relatedTopics.joined(separator: " · ")).font(.secondaryText)
                }
                if let f = n.followUps, !f.isEmpty {
                    header("Follow-up investigations")
                    ForEach(f, id: \.self) { Label($0, systemImage: "arrow.turn.down.right").font(.secondaryText) }
                }
                if !n.linkedNoteIds.isEmpty {
                    header("Linked notes")
                    VStack(alignment: .leading, spacing: Space.xs) {
                        ForEach(n.linkedNoteIds, id: \.self) { id in
                            Button(notes.first { $0.id == id }?.title ?? "Note \(id)") { selected = id }.buttonStyle(.link)
                        }
                    }
                }
            }
            .padding(Layout.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var history: some View {
        ScrollView {
            Card(title: "Earlier versions", plain: true) {
                if revisions.isEmpty { CardEmpty(icon: "clock.arrow.circlepath", text: "No earlier versions") }
                ForEach(revisions) { r in
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text("\(AgentUI.when(r.at)) · changed by \(r.by == "user" ? "you" : "the agent")").font(.label)
                        Text((r.snapshot["summary"]?.text ?? "") + "\n" + ReplyParts.plainText(r.snapshot["findings"]?.text ?? "").prefix(600))
                            .font(.captionText).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                    Divider()
                }
            }
        }
        .frame(width: 420, height: 380)
    }

    private func chip(_ t: String, _ icon: String, _ kind: String) -> some View {
        Label(t, systemImage: icon).font(.captionText).padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
            .background(Capsule().fill(Theme.surfaceSecondary))
            .accessibilityLabel("\(kind): \(t)")
    }

    private func header(_ t: String) -> some View {
        Overline(t).accessibilityAddTraits(.isHeader)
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
    @State private var saving = false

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
                Text("The current version is kept in the note’s history.").font(.captionText).foregroundStyle(.secondary)
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .sheetTitle(note == nil ? "New Research Note" : "Edit Note")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }
                    .disabled(saving || title.trimmingCharacters(in: .whitespaces).isEmpty)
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
        saving = true
        defer { saving = false }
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
        } catch {
            self.error = "Couldn’t save the note. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

// MARK: - Reports

struct AgentReportsTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Binding var selected: Int?
    @State private var reports: [AgentReport] = []
    @State private var loaded = false
    @State private var report: AgentReport?
    @State private var kind = ""
    @State private var deleting: AgentReport?
    @State private var copied = false
    @State private var listError: String?
    @State private var reportError: String?
    @State private var error: String?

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
                if let listError {
                    ErrorBanner(message: listError, onDismiss: { self.listError = nil }, onRetry: { Task { await loadList() } })
                }
                List(reports) { r in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(r.title).font(.rowTitle).lineLimit(2)
                        Text(AgentUI.when(r.createdAt) + (r.outcome.map { " · \($0.prefix(60))" } ?? ""))
                            .font(.captionText).foregroundStyle(.secondary).lineLimit(1)
                    }
                    .selectableRow(selected == r.id) { selected = r.id }
                }
                .themedScroll()
                .overlay {
                    if !loaded {
                        if listError == nil { LoadingState() }
                    } else if reports.isEmpty {
                        EmptyState(icon: "doc.text.magnifyingglass", title: kind.isEmpty ? "No reports yet" : "No reports of this kind",
                                   message: kind.isEmpty ? nil : "Choose All reports to see the others.")
                    }
                }
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.md)
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)
            Group {
                if let report {
                    detail(report)
                } else if let reportError {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t open this report", message: reportError,
                               actionTitle: "Try Again") { Task { await loadReport() } }
                } else if selected != nil {
                    LoadingState()
                } else {
                    EmptyState(icon: "doc.text.magnifyingglass", title: "No report selected",
                               message: "Reports are written automatically after substantial tasks.")
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: "\(kind)|\(events.dataVersion)") { await loadList() }
        .task(id: selected) { copied = false; await loadReport() }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" }, message: "The task and its journal stay.") { r in
            Task { await delete(r) }
        }
    }

    private func loadList() async {
        guard let api else { return }
        do {
            reports = try await api.get("/agent/reports", query: kind.isEmpty ? [:] : ["kind": kind])
            loaded = true
            listError = nil
            if selected == nil { selected = reports.first?.id }
        } catch is CancellationError {
        } catch {
            listError = "Couldn’t load the reports. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func loadReport() async {
        guard let id = selected else { report = nil; reportError = nil; return }
        guard let api else { return }
        if report?.id != id { report = nil }
        do {
            report = try await api.get("/agent/reports/\(id)")
            reportError = nil
        } catch is CancellationError {
        } catch {
            reportError = "Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete(_ r: AgentReport) async {
        guard let api else { return }
        do {
            try await api.delete("/agent/reports/\(r.id)")
            selected = nil
            events.dataChanged()
        } catch {
            self.error = "Couldn’t delete “\(r.title)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func detail(_ r: AgentReport) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        Text(r.title).font(.pageTitle).textSelection(.enabled).accessibilityAddTraits(.isHeader)
                        Text(AgentUI.when(r.createdAt)).font(.captionText).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(markdown(r), forType: .string)
                        copied = true
                        AccessibilityNotification.Announcement("Report copied").post()
                    } label: {
                        Label(copied ? "Copied" : "Copy as Markdown", systemImage: copied ? "checkmark" : "doc.on.doc")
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
                            Text(x.tool ?? "").font(.captionText.monospaced())
                            Text(x.purpose ?? x.summary ?? "").font(.captionText).foregroundStyle(.secondary).lineLimit(2)
                        }
                        .accessibilityElement(children: .combine)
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
                    .font(.smallText).foregroundStyle(Theme.textMuted)
            }
            .padding(Layout.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func sectionTitle(_ t: String) -> some View {
        Overline(t).accessibilityAddTraits(.isHeader)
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
    @State private var loaded = false
    @State private var onlySaved = false
    @State private var error: String?

    var body: some View {
        PageScroll {
            HStack(alignment: .firstTextBaseline, spacing: Space.md) {
                Toggle("Saved only", isOn: $onlySaved).toggleStyle(.switch).controlSize(.small)
                Spacer()
                Text("Only discoveries scoring above your threshold are kept (Settings → Agent → Discovery).")
                    .font(.captionText).foregroundStyle(.secondary).multilineTextAlignment(.trailing)
            }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } }) }
            if !loaded {
                if error == nil { LoadingState() }
            } else if items.isEmpty {
                if onlySaved {
                    EmptyState(icon: "bookmark", title: "No saved discoveries",
                               message: "Save a discovery to keep it here.")
                } else {
                    EmptyState(icon: "sparkle.magnifyingglass", title: "No discoveries yet",
                               message: "The agent explores your interests on its schedule (needs the AI running).")
                }
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 380), spacing: Layout.gap, alignment: .top)], spacing: Layout.gap) {
                ForEach(items) { d in card(d) }
            }
        }
        .task(id: "\(onlySaved)|\(events.dataVersion)") { await load() }
    }

    private func load() async {
        guard let api else { return }
        do {
            items = try await api.get("/agent/discoveries", query: onlySaved ? ["saved": "true"] : [:])
            loaded = true
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load the discoveries. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func card(_ d: AgentDiscovery) -> some View {
        Card(fillHeight: true) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(d.topic).font(.cardTitle).accessibilityAddTraits(.isHeader)
                    Text([d.interest, AppTime.date(d.createdAt, year: true)].compactMap { $0 }.joined(separator: " · "))
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Spacer()
                Text("Score \(d.score)/10").font(.captionText.weight(.semibold)).foregroundStyle(.secondary)
                    .accessibilityLabel("Agent’s score: \(d.score) of 10")
            }
            Text(d.description).font(.secondaryText).fixedSize(horizontal: false, vertical: true)
            if let w = d.why { Label(w, systemImage: "lightbulb").font(.captionText).foregroundStyle(.secondary) }
            if !d.relatedTopics.isEmpty {
                Text("Related: " + d.relatedTopics.joined(separator: " · ")).font(.captionText).foregroundStyle(.secondary)
            }
            SourceLinks(sources: d.sources)
            Spacer(minLength: 0)
            HStack {
                Button { Task { await patch(d, saved: !d.saved) } } label: {
                    Label(d.saved ? "Saved" : "Save", systemImage: d.saved ? "bookmark.fill" : "bookmark")
                }
                .accessibilityValue(d.saved ? "Saved" : "Not saved")
                if d.deeperTaskId == nil {
                    Button { Task { await deeper(d) } } label: { Label("Research Deeper", systemImage: "magnifyingglass") }
                } else {
                    Label("Deeper research started", systemImage: "checkmark").font(.captionText).foregroundStyle(.secondary)
                }
                Spacer()
                IconButton(icon: "xmark", help: "Not interested") { Task { await patch(d, dismissed: true) } }
            }
        }
    }

    private func patch(_ d: AgentDiscovery, saved: Bool? = nil, dismissed: Bool? = nil) async {
        guard let api else { return }
        struct Body: Encodable { let saved: Bool?; let dismissed: Bool? }
        do {
            let _: AgentDiscovery = try await api.patch("/agent/discoveries/\(d.id)", Body(saved: saved, dismissed: dismissed))
            events.dataChanged()
        } catch {
            let what = dismissed == true ? "hide" : saved == true ? "save" : "unsave"
            self.error = "Couldn’t \(what) “\(d.topic)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func deeper(_ d: AgentDiscovery) async {
        guard let api else { return }
        do {
            let _: AgentTask = try await api.post("/agent/discoveries/\(d.id)/research", [String: String]())
            events.dataChanged()
        } catch {
            self.error = "Couldn’t start deeper research on “\(d.topic)”. Try again in a moment. (\(error.localizedDescription))"
        }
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
    @State private var error: String?

    static let order = ["preference", "objective", "project", "research", "knowledge", "decision", "agent_task", "observation"]

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack {
                Picker("Category", selection: $category) {
                    Text("All categories").tag("")
                    ForEach(Self.order, id: \.self) { Text(label($0)).tag($0) }
                }
                .labelsHidden().fixedSize()
                SearchField(prompt: "Search memory", text: $query).frame(minWidth: 140, maxWidth: 220)
                Spacer()
                Button { adding = true } label: { Label("Add Memory", systemImage: "plus") }
            }
            .padding(.horizontal, Layout.page).padding(.top, Space.md)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    .padding(.horizontal, Layout.page)
            }
            List {
                ForEach(list?.items ?? []) { m in
                    HStack(alignment: .top, spacing: Space.md) {
                        Text(label(m.category)).font(.captionText).foregroundStyle(.secondary).frame(width: 120, alignment: .leading)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(m.content).textSelection(.enabled)
                            Text([m.source.map { "from \($0)" }, "used \(m.useCount)×",
                                  "updated \(AppTime.date(m.updatedAt))"].compactMap { $0 }.joined(separator: " · "))
                                .font(.smallText).foregroundStyle(Theme.textMuted)
                        }
                        Spacer()
                        HStack(spacing: Space.xxs) {
                            ForEach(1...5, id: \.self) { i in
                                Image(systemName: i <= m.importance ? "star.fill" : "star").font(.smallText)
                                    .foregroundStyle(i <= m.importance ? Theme.accent : Theme.textMuted)
                            }
                        }
                        .help("Importance: \(m.importance) of 5")
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("Importance: \(m.importance) of 5")
                        IconButton(icon: "pencil", help: "Edit memory") { editing = m }
                        IconButton(icon: "trash", help: "Delete memory", role: .destructive) { deleting = m }
                    }
                    .padding(.vertical, Space.xs)
                }
            }
            .themedScroll()
            .overlay {
                if list == nil {
                    if error == nil { LoadingState() }
                } else if list?.items.isEmpty == true {
                    if query.isEmpty && category.isEmpty {
                        EmptyState(icon: "brain", title: "Nothing remembered yet",
                                   message: "The agent saves only lasting facts, decisions and findings — not every message.")
                    } else {
                        EmptyState(icon: "brain", title: "No memories match",
                                   message: "Try other words, or choose All categories.")
                    }
                }
            }
        }
        .task(id: "\(category)|\(query)|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { m in MemoryEditor(memory: m) { await load() } }
        .sheet(isPresented: $adding) { MemoryEditor(memory: nil) { await load() } }
        .confirmDelete($deleting, title: { _ in "Forget this memory?" }, message: "The agent and the assistant won’t use it any more.") { m in
            Task { await delete(m) }
        }
    }

    private func label(_ c: String) -> String {
        guard let cats = list?.categories else { return c.capitalized }
        let camel = c.split(separator: "_").enumerated().map { $0.offset == 0 ? String($0.element) : $0.element.capitalized }.joined()
        return cats[c] ?? cats[camel] ?? c.capitalized
    }

    private func load() async {
        guard let api else { return }
        var q: [String: String?] = ["q": query]
        if !category.isEmpty { q["category"] = category }
        do {
            list = try await api.get("/agent/memory", query: q)
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load the agent’s memory. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete(_ m: AgentMemory) async {
        guard let api else { return }
        do {
            try await api.delete("/agent/memory/\(m.id)")
            await load()
        } catch {
            self.error = "Couldn’t forget that memory. Try again in a moment. (\(error.localizedDescription))"
        }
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
    @State private var saving = false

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
                Button("Save") { Task { await save() } }
                    .disabled(saving || content.trimmingCharacters(in: .whitespaces).count < 3)
            }
        }
        .onAppear {
            if let m = memory { content = m.content; category = m.category; importance = m.importance }
        }
    }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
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
        } catch {
            self.error = "Couldn’t save the memory. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
