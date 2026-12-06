import AppKit
import SwiftUI

/// Settings → Notion: token (stored in Keychain), connection status, database mappings and sync.
struct NotionSettingsSection: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events

    @State private var status: NotionStatus?
    @State private var tokenField = ""
    @State private var working = false
    @State private var mappings: [NotionMapping] = []
    @State private var fields: [String: [NotionField]] = [:]
    @State private var editingEntity: NotionEntity?
    @State private var results: [NotionSyncResult] = []
    @State private var syncing: String?
    @State private var error: String?
    @State private var confirmRemove = false
    @State private var checked = false  // the first status check finished (ok or not)
    @State private var statusError: String?

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.connected == true)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing).help(statusText)
                }
            }
            if let statusError { ErrorBanner(message: statusError, onRetry: { Task { await load() } }) }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            HStack {
                SecureField("Integration token", text: $tokenField,
                            prompt: Text(status?.configured == true ? "Paste a new token to replace it" : "Paste your token (ntn_…)"))
                    .labelsHidden()  // in a grouped Form the label would take the row and hide the input box
                    .textFieldStyle(.roundedBorder)
                    .frame(minWidth: 260, maxWidth: .infinity)
                    .onSubmit { Task { await saveToken() } }
                Button(working ? "Checking…" : "Save & Test") { Task { await saveToken() } }
                    .disabled(tokenField.trimmingCharacters(in: .whitespaces).isEmpty || working)
            }
            if status?.configured == true {
                HStack {
                    Button("Test Connection") { Task { await refresh() } }
                    Spacer()
                    Button("Remove…", role: .destructive) { confirmRemove = true }
                }
            }
            Text("The token is saved in your macOS Keychain and given only to the local backend. It's never shown again, stored in the database, or logged. [How to create an integration](https://developers.notion.com/docs/create-a-notion-integration)")
                .font(.captionText).foregroundStyle(.secondary)
        } header: {
            Text("Notion")
        }
        .task { await load() }
        .confirmationDialog("Remove the Notion token?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove Token", role: .destructive) { Task { await removeToken() } }
        } message: { Text("Syncing stops. Nothing is deleted in Notion or in proto_1.") }
        .sheet(item: $editingEntity) { entity in
            NotionMappingEditor(entity: entity, fields: fields[entity.rawValue] ?? [],
                                existing: mappings.first { $0.entity == entity.rawValue }) { Task { await loadMappings() } }
        }

        if status?.configured == true {
            Section {
                ForEach(NotionEntity.allCases) { entity in
                    mappingRow(entity)
                }
                HStack {
                    Button(syncing == "all" ? "Syncing…" : "Sync All Now") { Task { await syncAll() } }
                        .disabled(syncing != nil || mappings.filter(\.enabled).isEmpty)
                    Spacer()
                }
                ForEach(results) { r in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text("\(r.entity.capitalized): \(r.summary)").font(.captionText)
                        ForEach(r.failed ?? [], id: \.self) { f in
                            Label("Not synced: \(f.title). \(f.error)", systemImage: "exclamationmark.triangle")
                                .font(.captionText).foregroundStyle(Theme.warning)
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
            } header: {
                Text("Notion databases")
            } footer: {
                Text("Sync sends app data to Notion (one way). Re-syncing updates the same pages instead of creating duplicates; if a page with the same title already exists in the database, it's linked rather than copied. Pages you delete in Notion aren't re-created, and deleting something here doesn't delete it in Notion.")
                    .font(.captionText).foregroundStyle(.secondary)
            }
        }
    }

    private var statusText: String {
        guard let s = status else { return checked ? "Couldn’t check" : "Checking…" }
        if !s.configured { return "Not connected" }
        if s.connected { return "Connected to \(s.workspaceName ?? "Notion") as \(s.botName ?? "integration")" }
        return s.error ?? "Token saved, but Notion isn't reachable"
    }

    private func mappingRow(_ entity: NotionEntity) -> some View {
        let m = mappings.first { $0.entity == entity.rawValue }
        return HStack {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(entity.label)
                Text(m.map { "→ \($0.dataSourceName ?? "Notion database") · \($0.syncedCount) synced\($0.enabled ? "" : " · paused")" }
                     ?? "Not linked")
                    .font(.captionText).foregroundStyle(.secondary)
            }
            Spacer()
            if m != nil {
                Button(syncing == entity.rawValue ? "Syncing…" : "Sync") { Task { await sync(entity) } }
                    .disabled(syncing != nil || m?.enabled != true)
                    .accessibilityLabel("Sync \(entity.label)")
            }
            Button(m == nil ? "Link Database…" : "Edit…") { editingEntity = entity }
                .accessibilityLabel(m == nil ? "Link a database for \(entity.label)" : "Edit the \(entity.label) link")
        }
    }

    // MARK: Actions

    private func load() async {
        await refresh()
        fields = (try? await api?.get("/notion/fields")) ?? [:]
        await loadMappings()
    }

    private func refresh() async {
        defer { checked = true }
        do {
            status = try await api?.get("/notion/status")
            statusError = nil
        } catch {
            statusError = "Couldn’t check the Notion connection. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func loadMappings() async {
        guard status?.configured == true, let api else { return }
        do { mappings = try await api.get("/notion/mappings") }
        catch { statusError = "Couldn’t load which Notion databases are linked. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func saveToken() async {
        guard let api else { return }
        let token = tokenField.trimmingCharacters(in: .whitespacesAndNewlines)
        working = true
        defer { working = false }
        do {
            struct Body: Encodable { let token: String; let validate: Bool }
            status = try await api.put("/notion/token", Body(token: token, validate: true))
            guard KeychainStore.save(token, for: .notionToken) else {
                error = "Connected, but the token couldn’t be saved to your Keychain, so it’ll be forgotten when proto_1 restarts. Unlock your login keychain, then click Save & Test again."
                return
            }
            tokenField = ""
            error = nil
            await loadMappings()
        } catch {
            self.error = "Couldn’t connect to Notion with that token. Check it, then click Save & Test again. (\(error.localizedDescription))"
        }
    }

    private func removeToken() async {
        try? await api?.delete("/notion/token")
        KeychainStore.delete(.notionToken)
        mappings = []
        results = []
        await refresh()
    }

    private func sync(_ entity: NotionEntity) async {
        guard let api else { return }
        syncing = entity.rawValue
        defer { syncing = nil }
        do {
            let r: NotionSyncResult = try await api.post("/notion/sync/\(entity.rawValue)", [String: String]())
            results = [r]
        } catch { results = [NotionSyncResult(entity: entity.rawValue, error: error.localizedDescription)] }
        await loadMappings()
    }

    private func syncAll() async {
        guard let api else { return }
        syncing = "all"
        defer { syncing = nil }
        do { results = try await api.post("/notion/sync", [String: String]()) }
        catch { self.error = "Couldn’t sync with Notion. Try again in a moment. (\(error.localizedDescription))" }
        await loadMappings()
    }
}

/// Pick a Notion database for an entity and map local fields to its columns.
struct NotionMappingEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let entity: NotionEntity
    let fields: [NotionField]
    let existing: NotionMapping?
    var onSaved: () -> Void

    @State private var query = ""
    @State private var databases: [NotionSearchResult] = []
    @State private var selected: NotionSearchResult?
    @State private var schema: NotionSchema?
    @State private var map: [String: String] = [:]
    @State private var enabled = true
    @State private var error: String?
    @State private var saving = false
    @State private var confirmUnlink = false

    var body: some View {
        Form {
            Section("Notion database for \(entity.label.lowercased())") {
                HStack {
                    TextField("Search", text: $query, prompt: Text("Search your shared databases"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                        .onSubmit { Task { await search() } }
                    Button("Search") { Task { await search() } }
                }
                if databases.isEmpty {
                    Text("Only databases you've shared with the integration appear (in Notion: ••• → Connections).")
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Picker("Database", selection: $selected) {
                    Text("Choose…").tag(NotionSearchResult?.none)
                    ForEach(databases) { Text($0.title).tag(NotionSearchResult?.some($0)) }
                }
            }
            if let schema {
                Section("Fields → Notion columns") {
                    ForEach(fields) { f in
                        Picker(f.label + (f.required ? " (required)" : ""), selection: binding(f.key)) {
                            Text("Don't sync").tag("")
                            ForEach(schema.properties.filter { compatible(f, $0) }) { p in
                                Text("\(p.name)  ·  \(p.type.replacingOccurrences(of: "_", with: " "))").tag(p.name)
                            }
                        }
                    }
                    Toggle("Enabled", isOn: $enabled)
                }
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .frame(minHeight: 480)
        .sheetTitle(existing == nil ? "Link \(entity.label) to Notion" : "Edit \(entity.label) Link")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if existing != nil {
                ToolbarItem(placement: .destructiveAction) { Button("Unlink…", role: .destructive) { confirmUnlink = true } }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(saving ? "Saving…" : "Save") { Task { await save() } }.disabled(schema == nil || saving)
            }
        }
        .confirmationDialog("Unlink \(entity.label) from Notion?", isPresented: $confirmUnlink, titleVisibility: .visible) {
            Button("Unlink", role: .destructive) { Task { await unlink() } }
        } message: {
            Text("Nothing is deleted in Notion or in the app. The record of which page belongs to which item is forgotten, so linking again later matches pages by title.")
        }
        .task {
            await search()
            if let e = existing {
                let current = NotionSearchResult(id: e.dataSourceId, object: "data_source", title: e.dataSourceName ?? "Linked database")
                if !databases.contains(where: { $0.id == e.dataSourceId }) { databases.insert(current, at: 0) }
                selected = databases.first { $0.id == e.dataSourceId }
                enabled = e.enabled
            }
        }
        .onChange(of: selected) { _, new in Task { await loadSchema(new) } }
    }

    private func binding(_ key: String) -> Binding<String> {
        Binding(get: { map[key] ?? "" }, set: { map[key] = $0.isEmpty ? nil : $0 })
    }

    private static let compatibility: [String: Set<String>] = [
        "text": ["title", "rich_text"], "choice": ["select", "status", "multi_select", "rich_text"],
        "status": ["status", "select", "checkbox", "rich_text"], "bool": ["checkbox", "status", "select"],
        "date": ["date"], "number": ["number"], "tags": ["multi_select", "rich_text"],
        "course": ["relation", "select", "rich_text"],
    ]

    private func compatible(_ f: NotionField, _ p: NotionProperty) -> Bool {
        f.required ? p.type == "title" : Self.compatibility[f.kind, default: []].contains(p.type)
    }

    private func search() async {
        guard let api else { return }
        do {
            databases = try await api.get("/notion/search", query: ["q": query.isEmpty ? nil : query, "kind": "data_source"])
            error = nil
        } catch { self.error = "Couldn’t search your Notion databases. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func loadSchema(_ db: NotionSearchResult?) async {
        guard let api, let db else { schema = nil; return }
        do {
            let s: NotionSchema = try await api.get("/notion/data_sources/\(db.id)", query: ["entity": entity.rawValue])
            schema = s
            if let e = existing, e.dataSourceId == db.id {
                map = Dictionary(uniqueKeysWithValues: e.propertyList.map { ($0.field, $0.property) })
            } else {
                map = Dictionary(uniqueKeysWithValues: (s.suggestedList ?? []).map { ($0.field, $0.property) })
            }
            error = nil
        } catch { self.error = "Couldn’t read that database’s columns. Choose it again, or check it’s shared with the integration. (\(error.localizedDescription))" }
    }

    private func save() async {
        guard let api, let schema else { return }
        saving = true
        defer { saving = false }
        do {
            let input = NotionMappingInput(dataSourceId: schema.id, dataSourceName: schema.title, propertyMap: map, enabled: enabled)
            let _: NotionMapping = try await api.put("/notion/mappings/\(entity.rawValue)", input)
            onSaved()
            dismiss()
        } catch { self.error = "Couldn’t save the link. Check the required fields, then click Save again. (\(error.localizedDescription))" }
    }

    private func unlink() async {
        do { try await api?.delete("/notion/mappings/\(entity.rawValue)"); onSaved(); dismiss() }
        catch { self.error = "Couldn’t unlink \(entity.label). Try again in a moment. (\(error.localizedDescription))" }
    }
}

/// Notes → Import from Notion: browse shared pages and copy one into a local note.
struct NotionImportSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    var onImported: (Int) -> Void

    @State private var query = ""
    @State private var results: [NotionSearchResult] = []
    @State private var selected: NotionSearchResult?
    @State private var page: NotionPage?
    @State private var courses: [Course] = []
    @State private var courseId: Int?
    @State private var error: String?
    @State private var loading = false
    @State private var searched = false  // the first search finished (ok or not)

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                SearchField(prompt: "Search Notion pages", text: $query) { Task { await search() } }
                Button("Search") { Task { await search() } }
            }
            .padding(Space.lg)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil },
                            onRetry: results.isEmpty ? { Task { await search() } } : nil)
                    .padding(.horizontal, Space.lg).padding(.bottom, Space.sm)
            }
            HSplitView {
                List(results) { r in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(r.title)
                        if let d = r.lastEditedTime { Text("Edited \(d.relativeDue)").font(.captionText).foregroundStyle(.secondary) }
                    }
                    .selectableRow(selected == r) { selected = r }
                }
                .overlay {
                    if !searched {
                        LoadingState(text: "Searching Notion…")
                    } else if results.isEmpty && error == nil {
                        EmptyState(icon: "doc.text.magnifyingglass", title: "No pages found",
                                   message: query.isEmpty ? "Only pages you've shared with the integration appear (in Notion: ••• → Connections)."
                                                          : "Nothing matches “\(query)”. Try another word, or share the page with the integration.")
                    }
                }
                .frame(minWidth: 220)
                ScrollView {
                    if loading { LoadingState(text: "Loading the page…") }
                    else if let page {
                        VStack(alignment: .leading, spacing: Space.md) {
                            Text(page.title).font(.pageTitle)
                            if page.truncated {
                                Label("Long page: only the first 500 blocks are shown and imported.", systemImage: "exclamationmark.triangle")
                                    .font(.captionText).foregroundStyle(Theme.warning)
                            }
                            MarkdownView(text: page.markdown)
                        }
                        .padding(Space.lg)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        Text("Select a page to preview it.").foregroundStyle(.secondary).padding(Space.lg)
                    }
                }
                .frame(minWidth: 360)
            }
            Divider()
            HStack {
                Text("Imports a copy. Later edits in Notion aren't pulled in.").font(.captionText).foregroundStyle(.secondary)
                Spacer()
                Picker("Course", selection: $courseId) {
                    Text("No course").tag(Int?.none)
                    ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
                }
                .frame(width: 220)
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Import as Note") { Task { await importPage() } }
                    .primaryAction().keyboardShortcut(.defaultAction).disabled(page == nil)
            }
            .padding(Space.lg)
        }
        .frame(width: 820, height: 560)
        .task {
            courses = (try? await api?.get("/courses")) ?? []
            await search()
        }
        .onChange(of: selected) { _, new in Task { await preview(new) } }
    }

    private func search() async {
        guard let api else { return }
        defer { searched = true }
        do {
            results = try await api.get("/notion/search", query: ["q": query.isEmpty ? nil : query, "kind": "page"])
            error = nil
        } catch { self.error = "Couldn’t search Notion. Check your connection in Settings → Notion, then search again. (\(error.localizedDescription))" }
    }

    private func preview(_ r: NotionSearchResult?) async {
        guard let api, let r else { page = nil; return }
        loading = true
        defer { loading = false }
        do { page = try await api.get("/notion/pages/\(r.id)") }
        catch { self.error = "Couldn’t open “\(r.title)”. Select it again to retry. (\(error.localizedDescription))" }
    }

    private func importPage() async {
        guard let api, let page else { return }
        do {
            struct Body: Encodable { let courseId: Int? }
            let note: Note = try await api.post("/notion/pages/\(page.id)/import", Body(courseId: courseId))
            events.dataChanged()
            dismiss()
            onImported(note.id)
        } catch { self.error = "Couldn’t import “\(page.title)”. Try again in a moment. (\(error.localizedDescription))" }
    }
}
