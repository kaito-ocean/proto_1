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
    @State private var error: String?
    @State private var importing = false

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                HStack {
                    Picker("", selection: $courseFilter) {
                        Text("All courses").tag(Int?.none)
                        ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
                    }
                    .labelsHidden()
                    Button { importing = true } label: { Image(systemName: "square.and.arrow.down") }
                        .buttonStyle(.borderless).help("Import from Notion")
                    Button { Task { await create() } } label: { Image(systemName: "square.and.pencil") }
                        .buttonStyle(.borderless).help("New note")
                }
                .padding([.horizontal, .top], 8)
                SearchField(prompt: "Search notes", text: $search).padding(8)
                List(selection: $selected) {
                    ForEach(notes) { n in
                        VStack(alignment: .leading, spacing: 3) {
                            Text(n.title).font(.headline).lineLimit(1)
                            Text(n.preview.isEmpty ? "Empty note" : n.preview)
                                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            HStack(spacing: 6) {
                                Text(n.updatedAt.relativeDue)
                                if let c = n.courseName { Text("· \(c)") }
                                if let l = n.lecture, !l.isEmpty { Text("· \(l)") }
                            }
                            .font(.caption2).foregroundStyle(.tertiary)
                        }
                        .padding(.vertical, 2)
                        .tag(n.id)
                        .contextMenu {
                            Button("Delete…", role: .destructive) { deletingNote = n }
                        }
                    }
                }
                .listStyle(.sidebar).themedScroll()
                .overlay {
                    if notes.isEmpty {
                        ContentUnavailableView(search.isEmpty ? "No notes" : "No matches", systemImage: "note.text")
                    }
                }
            }
            .frame(minWidth: 230, idealWidth: 270, maxWidth: 360)

            Group {
                if let id = selected {
                    NoteEditorView(noteId: id, courses: courses).id(id)
                } else {
                    ContentUnavailableView("Select or create a note", systemImage: "note.text",
                                           description: Text("Notes support Markdown. Link them to a course and lecture to find them later."))
                }
            }
            .frame(minWidth: 460, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Notes")
        .confirmDelete($deletingNote, title: { "Delete “\($0.title)”?" }) { n in Task { await delete(n.id) } }
        .sheet(isPresented: $importing) { NotionImportSheet { selected = $0 } }
        .task(id: "\(String(describing: courseFilter))|\(search)|\(events.dataVersion)") { await load() }
        .overlay(alignment: .bottom) { if let error { ErrorBanner(message: error) { self.error = nil }.padding() } }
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
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func create() async {
        guard let api else { return }
        do {
            let note: Note = try await api.post("/notes", NoteInput(title: "Untitled", content: "", courseId: courseFilter))
            events.dataChanged()
            selected = note.id
        } catch { self.error = error.localizedDescription }
    }

    private func delete(_ id: Int) async {
        do {
            try await api?.delete("/notes/\(id)")
            if selected == id { selected = nil }
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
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
                VStack(alignment: .leading, spacing: 8) {
                    TextField("Title", text: binding.title)
                        .textFieldStyle(.plain).font(.title2.weight(.semibold))
                    HStack {
                        Picker("Course", selection: binding.courseId) {
                            Text("No course").tag(Int?.none)
                            ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
                        }
                        .frame(maxWidth: 240)
                        TextField("Lecture / topic", text: Binding(binding.lecture, default: "")).frame(maxWidth: 220)
                        Spacer()
                        Text(status).font(.caption).foregroundStyle(.secondary)
                        Picker("", selection: $preview) {
                            Text("Edit").tag(false)
                            Text("Preview").tag(true)
                        }
                        .pickerStyle(.segmented).labelsHidden().frame(width: 130)
                    }
                }
                .padding()
                Divider()
                if let error { ErrorBanner(message: error) { self.error = nil }.padding(.horizontal) }
                if preview {
                    ScrollView { MarkdownView(text: binding.wrappedValue.content).padding().frame(maxWidth: .infinity, alignment: .leading) }
                } else {
                    TextEditor(text: binding.content)
                        .font(.body.monospaced())
                        .scrollContentBackground(.hidden)
                        .padding(8)
                }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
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
        } catch { self.error = error.localizedDescription }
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
            events.dataChanged()
        } catch { self.error = error.localizedDescription; status = "Not saved" }
    }
}

extension NoteInput: Equatable {
    static func == (a: NoteInput, b: NoteInput) -> Bool {
        a.title == b.title && a.content == b.content && a.courseId == b.courseId && a.lecture == b.lecture
    }
}
