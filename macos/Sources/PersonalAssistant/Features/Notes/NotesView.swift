import SwiftUI

struct NotesView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Binding var selected: Int?
    @State private var deletingNote: NoteSummary?

    @State private var notes: [NoteSummary] = []
    @State private var courses: [Course] = []
    @State private var courseFilter: Int?
    @State private var search = ""
    @State private var loaded = false
    @State private var error: String?
    @State private var retry: (() -> Void)?
    @State private var importing = false

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                VStack(spacing: Space.sm) {
                    HStack(spacing: Space.xs) {
                        SearchField(prompt: "Search notes", text: $search)
                        IconButton(icon: "square.and.pencil", help: "New note") { Task { await create() } }
                    }
                    HStack(spacing: Space.xs) {
                        Picker("Course", selection: $courseFilter) {
                            Text("All courses").tag(Int?.none)
                            ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
                        }
                        .labelsHidden()
                        IconButton(icon: "square.and.arrow.down", help: "Import from Notion") { importing = true }
                    }
                }
                .padding(.horizontal, Space.md).padding(.top, Space.md).padding(.bottom, Space.xs)
                List {
                    ForEach(notes) { n in
                        VStack(alignment: .leading, spacing: Space.xs) {
                            Text(n.title).font(.rowTitle).lineLimit(1)
                            Text(n.preview.isEmpty ? "Empty note" : n.preview)
                                .font(.captionText).foregroundStyle(.secondary).lineLimit(2)
                            Text(([n.updatedAt.relativeDue, n.courseName, n.lecture].compactMap { $0 }.filter { !$0.isEmpty })
                                .joined(separator: " · "))
                                .font(.smallText).foregroundStyle(selected == n.id ? Theme.onAccent : Theme.textMuted)
                                .lineLimit(1)
                        }
                        .padding(.vertical, Space.xxs)
                        .help(n.title)
                        .selectableRow(selected == n.id) { selected = n.id }
                        .contextMenu {
                            Button("Delete…", role: .destructive) { deletingNote = n }
                        }
                        .accessibilityAction(named: "Delete") { deletingNote = n }
                    }
                }
                .listStyle(.sidebar).themedScroll()
                .overlay {
                    if !loaded {
                        if let error {
                            EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your notes",
                                       message: error, actionTitle: "Try Again") { Task { await load() } }
                        } else {
                            LoadingState(text: "Loading notes…")
                        }
                    } else if notes.isEmpty {
                        if search.isEmpty {
                            EmptyState(icon: "note.text", title: "No notes",
                                       message: "Notes support Markdown and can be linked to a class.",
                                       actionTitle: "New Note") { Task { await create() } }
                        } else {
                            EmptyState(icon: "magnifyingglass", title: "No notes match “\(search)”",
                                       actionTitle: "Clear Search") { search = "" }
                        }
                    }
                }
            }
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)

            Group {
                if let id = selected {
                    NoteEditorView(noteId: id, courses: courses).id(id)
                } else {
                    EmptyState(icon: "note.text", title: "Choose or create a note", message: "Notes support Markdown. Link them to a class and lecture to find them later.")
                }
            }
            .frame(minWidth: 460, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Notes")
        .confirmDelete($deletingNote, title: { "Delete “\($0.title)”?" }) { n in Task { await delete(n.id) } }
        .sheet(isPresented: $importing) { NotionImportSheet { selected = $0 } }
        .task(id: "\(String(describing: courseFilter))|\(search)|\(events.dataVersion)") { await load() }
        .overlay(alignment: .bottom) {
            if loaded, let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry).padding(Space.lg)
            }
        }
    }

    private func load() async {
        guard let api else { return }
        if !search.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
        if Task.isCancelled { return }
        do {
            async let n: [NoteSummary] = api.get("/notes", query: ["q": search.isEmpty ? nil : search,
                                                                  "course_id": courseFilter.map(String.init)])
            async let c: [Course] = api.get("/courses")
            (notes, courses) = try await (n, c)
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your notes. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func create() async {
        guard let api else { return }
        do {
            let note: Note = try await api.post("/notes", NoteInput(title: "Untitled", content: "", courseId: courseFilter))
            events.dataChanged()
            selected = note.id
        } catch {
            self.error = "Couldn’t create a note. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await create() } }
        }
    }

    private func delete(_ id: Int) async {
        do {
            try await api?.delete("/notes/\(id)")
            if selected == id { selected = nil }
            events.dataChanged()
        } catch {
            self.error = "Couldn’t delete this note. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await delete(id) } }
        }
    }
}

/// Edits one note. Changes save automatically a moment after you stop typing.
struct NoteEditorView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let noteId: Int
    let courses: [Course]

    @State private var input: NoteInput?
    @State private var lastSaved: NoteInput?
    @AppStorage("notePreview") private var preview = false
    @State private var status = ""
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let binding = Binding($input) {
                VStack(alignment: .leading, spacing: Space.sm) {
                    HStack(spacing: Space.md) {
                        TextField("Title", text: binding.title)
                            .textFieldStyle(.plain).font(.pageTitle)
                        Text(status).font(.captionText).foregroundStyle(.secondary).fixedSize()
                        Picker("View", selection: $preview) {
                            Text("Edit").tag(false)
                            Text("Preview").tag(true)
                        }
                        .pickerStyle(.segmented).labelsHidden().fixedSize()
                    }
                    HStack(spacing: Space.md) {
                        Picker("Course", selection: binding.courseId) {
                            Text("No course").tag(Int?.none)
                            ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
                        }
                        .frame(maxWidth: 240)
                        TextField("Lecture / topic", text: Binding(binding.lecture, default: "")).frame(maxWidth: 220)
                        Spacer(minLength: 0)
                    }
                }
                .padding(Space.lg)
                Divider()
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: {
                        Task { await saveNow(input, previous: lastSaved) }
                    })
                    .padding(.horizontal, Space.lg).padding(.top, Space.sm)
                }
                if preview {
                    ScrollView {
                        MarkdownView(text: binding.wrappedValue.content).padding(Space.lg)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                } else {
                    TextEditor(text: binding.content)
                        .font(.body.monospaced())
                        .scrollContentBackground(.hidden)
                        .padding(Space.sm)
                        .accessibilityLabel("Note text")
                }
            } else if let error {
                EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t open this note",
                           message: error, actionTitle: "Try Again") { Task { await load() } }
                    .frame(maxHeight: .infinity)
            } else {
                LoadingState(text: "Opening note…").frame(maxHeight: .infinity)
            }
        }
        .task { await load() }
        .task(id: input.map { "\($0.title)|\($0.content)|\(String(describing: $0.courseId))|\($0.lecture ?? "")" }) {
            await autosave()
        }
        .onDisappear { Task { [input, lastSaved] in await saveNow(input, previous: lastSaved) } }
    }

    private func load() async {
        guard let api else { return }
        do {
            let n: Note = try await api.get("/notes/\(noteId)")
            let i = NoteInput(title: n.title, content: n.content, courseId: n.courseId, lecture: n.lecture)
            input = i
            lastSaved = i
            status = "Saved"
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func autosave() async {
        guard let input, input != lastSaved else { return }
        status = "Editing…"
        try? await Task.sleep(for: .milliseconds(800))  // debounce
        if Task.isCancelled { return }
        await saveNow(input, previous: lastSaved)
    }

    private func saveNow(_ value: NoteInput?, previous: NoteInput?) async {
        guard let api, var value, value != previous else { return }
        if value.title.trimmingCharacters(in: .whitespaces).isEmpty { value.title = "Untitled" }
        if value.lecture?.isEmpty == true { value.lecture = nil }
        do {
            let _: Note = try await api.patch("/notes/\(noteId)", value)
            lastSaved = value
            status = "Saved"
            error = nil
            events.dataChanged()
        } catch {
            self.error = "Couldn’t save this note. Your text is still here; try again in a moment. (\(error.localizedDescription))"
            status = "Not saved"
        }
    }
}

extension NoteInput: Equatable {
    static func == (a: NoteInput, b: NoteInput) -> Bool {
        a.title == b.title && a.content == b.content && a.courseId == b.courseId && a.lecture == b.lecture
    }
}
