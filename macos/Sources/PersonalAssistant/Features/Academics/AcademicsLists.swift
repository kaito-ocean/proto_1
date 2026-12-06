import AppKit
import AVKit
import Charts
import SwiftUI
import UniformTypeIdentifiers

// Lists shared by the Academics tabs and each class page: materials, lectures, notes, grade history.

let docCategories = ["lecture_notes", "slides", "textbook", "homework", "study_guide", "exam_review", "paper",
                     "notes", "syllabus", "other"]

struct CoursePicker: View {
    let courses: [Course]
    @Binding var selection: Int?
    var noneLabel = "No course"

    var body: some View {
        Picker("Class", selection: $selection) {
            Text(noneLabel).tag(Int?.none)
            ForEach(courses) { Text($0.name).tag(Optional($0.id)) }
        }
        .fixedSize()
    }
}

/// Academic term from a course's free-text "semester" (e.g. "Fall 2026"; Canvas's "Autumn" shows as Fall).
struct Term: Hashable, Comparable {
    static let seasons = ["Spring", "Summer", "Fall", "Winter"]
    let season: String?
    let year: Int?
    let raw: String

    init(_ s: String?) {
        let raw = (s ?? "").trimmingCharacters(in: .whitespaces)
        self.raw = raw
        let lower = raw.lowercased()
        let map = ["autumn": "Fall", "fall": "Fall", "winter": "Winter", "spring": "Spring", "summer": "Summer"]
        season = map.first { lower.contains($0.key) }?.value
        year = raw.split(whereSeparator: { !$0.isNumber }).compactMap { Int($0) }.first { (2000...2100).contains($0) }
    }

    init(season: String?, year: Int?) {
        self.season = season
        self.year = year
        raw = [season, year.map(String.init)].compactMap { $0 }.joined(separator: " ")
    }

    var label: String {
        if raw.isEmpty { return "No term" }
        if let season { return year.map { "\(season) \($0)" } ?? season }
        return raw
    }

    /// Newest first: by year, then Winter < Spring < Summer < Fall within a year (Winter starts the year).
    static func < (a: Term, b: Term) -> Bool {
        let order = ["Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3]
        return ((a.year ?? 0), order[a.season ?? ""] ?? -1, a.raw) < ((b.year ?? 0), order[b.season ?? ""] ?? -1, b.raw)
    }

    static var current: Term {
        let c = AppTime.calendar.dateComponents([.year, .month], from: .now)
        let m = c.month ?? 1
        let season = m <= 1 ? "Winter" : m <= 5 ? "Spring" : m <= 7 ? "Summer" : m <= 11 ? "Fall" : "Winter"
        return Term(season: season, year: c.year)
    }
}

// MARK: - Materials

struct MaterialsList: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var courseId: Int? = nil  // a class page shows only that class; the Materials tab can filter
    @State private var docs: [AcadDocument] = []
    @State private var courses: [Course] = []
    @State private var loaded = false
    @State private var filter: Int?
    @State private var category = "lecture_notes"
    @State private var uploading: String?
    @State private var error: String?
    @State private var retry: (() -> Void)?
    @State private var deleting: AcadDocument?
    @State private var opening: AcadDocument?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack(spacing: Space.sm) {
                if courseId == nil { CoursePicker(courses: courses, selection: $filter, noneLabel: "All classes") }
                Spacer()
                Picker("Add as", selection: $category) {
                    ForEach(docCategories, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ").capitalized).tag($0) }
                }
                .fixedSize()
                Button { pickFiles() } label: {
                    LoadingLabel(title: uploading.map { "Adding \($0)…" } ?? "Add Files", icon: "plus", loading: uploading != nil)
                        .lineLimit(1)
                }
                .disabled(uploading != nil)
            }
            if !loaded {
                if let error {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your materials",
                               message: error, actionTitle: "Try Again") { Task { await load() } }
                } else {
                    LoadingState(text: "Loading materials…")
                }
            } else {
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                let shown = docs.filter { courseId != nil || filter == nil || $0.courseId == filter }
                if shown.isEmpty {
                    EmptyState(icon: "doc.on.doc", title: "No materials yet",
                               message: "Add syllabuses, slides and notes: PDF, Word, PowerPoint, Excel, text, Markdown, or photos of notes. You can open them here and ask the assistant about them.",
                               actionTitle: "Add Files") { pickFiles() }
                } else {
                    VStack(spacing: 0) {
                        ForEach(shown) { d in
                            row(d)
                            if d.id != shown.last?.id { Divider() }
                        }
                    }
                }
            }
        }
        .task(id: "\(courseId ?? -1)|\(events.dataVersion)") { await load(); await pollWhileProcessing() }
        .sheet(item: $opening) { DocumentViewer(document: $0) }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" },
                       message: "The file and its search index are removed from proto_1.") { d in Task { await delete(d) } }
    }

    private func row(_ d: AcadDocument) -> some View {
        HStack(spacing: Space.md) {
            Image(systemName: icon(d)).foregroundStyle(d.category == "syllabus" ? Theme.accent : .secondary)
                .frame(width: IconSize.large).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xxs) {
                (Text(d.title) + Text(d.version.map { $0 > 1 ? "  v\($0)" : "" } ?? "").foregroundColor(.secondary))
                    .lineLimit(1).help(d.title)
                Text([courseId == nil ? (d.course ?? "No class") : nil, d.category.replacingOccurrences(of: "_", with: " ").capitalized,
                      d.pages.map { "\($0) pages" }].compactMap { $0 }.joined(separator: " · "))
                    .font(.captionText).foregroundStyle(.secondary)
            }
            Spacer()
            if d.status == "failed" {
                Label(d.error ?? "Couldn’t read this file", systemImage: "exclamationmark.triangle")
                    .font(.captionText).foregroundStyle(Theme.danger).lineLimit(1)
                    .help(d.error ?? "")
            } else if d.status != "indexed" {
                Text("Reading…").font(.captionText).foregroundStyle(.secondary)
            }
            Button("Open") { opening = d }
            IconButton(icon: "trash", help: "Delete “\(d.title)”") { deleting = d }
        }
        .padding(.vertical, Space.sm)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { opening = d }
    }

    private func icon(_ d: AcadDocument) -> String {
        switch d.category {
        case "slides": "rectangle.on.rectangle"
        case "textbook": "book"
        case "syllabus": "list.bullet.rectangle"
        case "transcript": "waveform"
        default: d.isPDF ? "doc.richtext" : "doc.text"
        }
    }

    private func load() async {
        courses = (try? await api?.get("/courses", query: ["include_archived": "true"])) ?? []
        do {
            docs = try await api?.get("/academic/documents", query: ["course_id": courseId.map(String.init)]) ?? []
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your materials. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func pollWhileProcessing() async {
        while !Task.isCancelled && docs.contains(where: { $0.status == "pending" }) {
            try? await Task.sleep(for: .seconds(4))
            await load()
        }
    }

    private func pickFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = [.pdf, .plainText, .image, .presentation, .spreadsheet, .rtf, .html, .data]
        guard panel.runModal() == .OK else { return }
        let urls = panel.urls
        let target = courseId ?? filter
        Task {
            for url in urls {
                uploading = url.lastPathComponent
                do {
                    let data = try Data(contentsOf: url)
                    let _: AcadDocument = try await api!.upload("/academic/documents", data: data, filename: url.lastPathComponent,
                                                                query: ["course_id": target.map(String.init), "category": category])
                } catch {
                    self.error = "Couldn’t add “\(url.lastPathComponent)”. Check the file can be opened, then add it again. (\(error.localizedDescription))"
                    retry = nil
                }
            }
            uploading = nil
            await load()
            await pollWhileProcessing()
        }
    }

    private func delete(_ d: AcadDocument) async {
        struct R: Decodable { let deleted: String }
        do {
            let _: R = try await api!.deleting("/academic/documents/\(d.id)")
        } catch {
            self.error = "Couldn’t delete “\(d.title)”. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await delete(d) } }
            return
        }
        await load()
    }
}

// MARK: - Lectures

struct LecturesList: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var courseId: Int? = nil
    var openNote: (Int) -> Void = { _ in }
    @State private var lectures: [AcadLecture] = []
    @State private var courses: [Course] = []
    @State private var loaded = false
    @State private var filter: Int?
    @State private var uploading = false
    @State private var opening: AcadLecture?
    @State private var deleting: AcadLecture?
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack(spacing: Space.sm) {
                if courseId == nil { CoursePicker(courses: courses, selection: $filter, noneLabel: "All classes") }
                Spacer()
                Button { pick() } label: { LoadingLabel(title: uploading ? "Adding…" : "Add Recording", icon: "plus", loading: uploading) }
                    .disabled(uploading)
            }
            Text("Recordings are transcribed on this Mac, then summarised. Only record lectures you’re allowed to record.")
                .font(.captionText).foregroundStyle(.secondary)
            if !loaded {
                if let error {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your lectures",
                               message: error, actionTitle: "Try Again") { Task { await load() } }
                } else {
                    LoadingState(text: "Loading lectures…")
                }
            } else {
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                let shown = lectures.filter { courseId != nil || filter == nil || $0.courseId == filter }
                if shown.isEmpty {
                    EmptyState(icon: "waveform", title: "No lecture recordings",
                               message: "Add a recording to get a searchable transcript and lecture notes.",
                               actionTitle: "Add Recording") { pick() }
                } else {
                    VStack(spacing: 0) {
                        ForEach(shown) { l in
                            row(l)
                            if l.id != shown.last?.id { Divider() }
                        }
                    }
                }
            }
        }
        .task(id: "\(courseId ?? -1)|\(events.dataVersion)") { await load(); await poll() }
        .sheet(item: $opening) { l in
            LectureDetail(lecture: l, courses: courses, openNote: openNote) { Task { await load() } }
        }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" },
                       message: "The recording, its transcript and its notes are deleted from this Mac.") { l in
            Task { await delete(l) }
        }
    }

    private func row(_ l: AcadLecture) -> some View {
        HStack(spacing: Space.md) {
            Image(systemName: "waveform").foregroundStyle(Theme.accent).frame(width: IconSize.large).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(l.title).lineLimit(1).help(l.title)
                Text([courseId == nil ? courses.first { $0.id == l.courseId }?.name : nil, l.recordedOn, l.length]
                    .compactMap { $0 }.joined(separator: " · "))
                    .font(.captionText).foregroundStyle(.secondary)
            }
            Spacer()
            switch l.status {
            case "done": EmptyView()
            case "failed":
                Label(l.error ?? "Couldn’t process this recording", systemImage: "exclamationmark.triangle")
                    .font(.captionText).foregroundStyle(Theme.danger).lineLimit(1)
                    .help(l.error ?? "")
            default:
                ProgressView(value: Double(l.progressPercent), total: 100).frame(width: 90)
                    .accessibilityLabel("\(l.status.capitalized), \(l.progressPercent)%")
                Text(l.status.capitalized).font(.captionText).foregroundStyle(.secondary).accessibilityHidden(true)
            }
            Button("Open") { opening = l }
            IconButton(icon: "trash", help: "Delete “\(l.title)”") { deleting = l }
        }
        .padding(.vertical, Space.sm)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { opening = l }
    }

    private func load() async {
        courses = (try? await api?.get("/courses", query: ["include_archived": "true"])) ?? []
        do {
            lectures = try await api?.get("/academic/lectures", query: ["course_id": courseId.map(String.init)]) ?? []
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your lectures. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func poll() async {
        while !Task.isCancelled && lectures.contains(where: { !["done", "failed"].contains($0.status) }) {
            try? await Task.sleep(for: .seconds(5))
            await load()
        }
    }

    private func pick() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.audio, .movie, .mpeg4Movie, .mpeg4Audio, .mp3, .wav]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        uploading = true
        let target = courseId ?? filter
        Task {
            defer { uploading = false }
            do {
                let data = try Data(contentsOf: url)
                let _: AcadLecture = try await api!.upload("/academic/lectures", data: data, filename: url.lastPathComponent,
                                                           query: ["course_id": target.map(String.init),
                                                                   "title": url.deletingPathExtension().lastPathComponent])
            } catch {
                self.error = "Couldn’t add “\(url.lastPathComponent)”. Check the file can be opened, then add it again. (\(error.localizedDescription))"
                retry = nil
            }
            await load()
            await poll()
        }
    }

    private func delete(_ l: AcadLecture) async {
        struct R: Decodable { let deleted: String }
        do {
            let _: R = try await api!.deleting("/academic/lectures/\(l.id)")
        } catch {
            self.error = "Couldn’t delete “\(l.title)”. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await delete(l) } }
            return
        }
        await load()
    }
}

/// One lecture: play the recording, read or edit its notes, save them as a note, delete it.
struct LectureDetail: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(DataEvents.self) private var events
    let lecture: AcadLecture
    let courses: [Course]
    var openNote: (Int) -> Void
    var onChanged: () -> Void

    @State private var title = ""
    @State private var notes = ""
    @State private var courseId: Int?
    @State private var editing = false
    @State private var player: AVPlayer?
    @State private var saving = false
    @State private var confirmDiscard = false
    @State private var confirmDelete = false
    @State private var audioFailed = false
    @State private var error: String?
    @State private var retry: (() -> Void)?
    @State private var info: String?

    private var changed: Bool {
        title != lecture.title || notes != (lecture.summary ?? "") || courseId != lecture.courseId
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: Space.md) {
                TextField("Title", text: $title).textFieldStyle(.plain).font(.pageTitle)
                Spacer()
                CoursePicker(courses: courses, selection: $courseId)
            }
            .padding(.horizontal, Space.lg).padding(.top, Space.lg).padding(.bottom, Space.sm)
            if let player {
                AudioPlayerView(player: player).frame(height: 44).padding(.horizontal, Space.lg)
            } else if lecture.hasAudio == false {
                Text("The recording file is missing.").font(.captionText).foregroundStyle(.secondary).padding(.horizontal, Space.lg)
            } else if audioFailed {
                Text("Couldn’t load the recording. Close and open this lecture again to retry.")
                    .font(.captionText).foregroundStyle(.secondary).padding(.horizontal, Space.lg)
            }
            HStack {
                Text("Lecture notes").font(.sectionTitle)
                if lecture.status != "done" { Text("· still \(lecture.status)").font(.captionText).foregroundStyle(.secondary) }
                Spacer()
                Picker("Notes view", selection: $editing) {
                    Text("Read").tag(false)
                    Text("Edit").tag(true)
                }
                .pickerStyle(.segmented).labelsHidden().fixedSize()
            }
            .padding(.horizontal, Space.lg).padding(.top, Space.md)
            Group {
                if editing {
                    TextEditor(text: $notes).font(.body.monospaced()).scrollContentBackground(.hidden)
                        .accessibilityLabel("Lecture notes")
                        .padding(Space.sm)
                        .insetBackground()
                } else if notes.isEmpty {
                    EmptyState(icon: "text.alignleft", title: "No notes yet",
                               message: lecture.status == "done" ? "Switch to Edit to write some." : "Notes appear after the recording is processed.")
                } else {
                    ScrollView { MarkdownView(text: notes).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, Space.xs) }
                }
            }
            .padding(.horizontal, Space.lg).padding(.vertical, Space.sm)
            .frame(maxHeight: .infinity)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                    .padding(.horizontal, Space.lg)
            }
            if let info {
                Banner(message: info, icon: "checkmark.circle.fill", color: Theme.success) { self.info = nil }
                    .padding(.horizontal, Space.lg)
            }
            Divider()
            HStack {
                Button("Delete Recording…", role: .destructive) { confirmDelete = true }
                Button { Task { await saveAsNote() } } label: { Label("Copy to Notes", systemImage: "note.text.badge.plus") }
                    .disabled(notes.isEmpty)
                Spacer()
                Button("Close") { if changed { confirmDiscard = true } else { dismiss() } }
                    .keyboardShortcut(.cancelAction)
                Button { Task { await save() } } label: { LoadingLabel(title: "Save", loading: saving) }
                    .primaryAction().disabled(!changed || saving || title.trimmingCharacters(in: .whitespaces).isEmpty)
                    .keyboardShortcut("s", modifiers: .command)
            }
            .padding(Space.md)
        }
        .frame(minWidth: 640, idealWidth: 760, minHeight: 560, idealHeight: 720)
        .onAppear {
            title = lecture.title
            notes = lecture.summary ?? ""
            courseId = lecture.courseId
        }
        .task { await loadAudio() }
        .onDisappear { player?.pause() }
        .confirmationDialog("Discard your changes?", isPresented: $confirmDiscard) {
            Button("Discard Changes", role: .destructive) { dismiss() }
            Button("Keep Editing", role: .cancel) {}
        }
        .confirmationDialog("Delete “\(lecture.title)”?", isPresented: $confirmDelete) {
            Button("Delete", role: .destructive) { Task { await delete() } }
        } message: { Text("The recording, its transcript and its notes are deleted from this Mac.") }
    }

    private func loadAudio() async {
        guard lecture.hasAudio != false, let api else { return }
        guard let data = try? await api.data("/academic/lectures/\(lecture.id)/audio") else { audioFailed = true; return }
        let dir = FileManager.default.temporaryDirectory.appending(path: "proto_1-lectures", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let url = dir.appending(path: "lecture-\(lecture.id).m4a")
        guard (try? data.write(to: url, options: .atomic)) != nil else { audioFailed = true; return }
        player = AVPlayer(url: url)
    }

    private func save() async {
        guard let api else { return }
        struct Body: Encodable { let title: String; let summary: String; let courseId: Int? }
        saving = true
        defer { saving = false }
        do {
            let _: AcadLecture = try await api.patch("/academic/lectures/\(lecture.id)",
                                                     Body(title: title.trimmingCharacters(in: .whitespaces), summary: notes, courseId: courseId))
            onChanged()
            dismiss()
        } catch {
            self.error = "Couldn’t save this lecture. Your changes are still here; try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await save() } }
        }
    }

    private func saveAsNote() async {
        guard let api else { return }
        do {
            let _: Note = try await api.post("/notes", NoteInput(title: title, content: notes, courseId: courseId, lecture: title))
            events.dataChanged()
            info = courseId == nil ? "Copied to Notes." : "Copied to Notes and linked to the class."
            error = nil; retry = nil
        } catch {
            self.error = "Couldn’t copy these notes to Notes. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await saveAsNote() } }
        }
    }

    private func delete() async {
        struct R: Decodable { let deleted: String }
        guard let api else { return }
        do {
            let _: R = try await api.deleting("/academic/lectures/\(lecture.id)")
            onChanged()
            dismiss()
        } catch {
            self.error = "Couldn’t delete “\(lecture.title)”. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await delete() } }
        }
    }
}

private struct AudioPlayerView: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVPlayerView {
        let v = AVPlayerView()
        v.player = player
        v.controlsStyle = .inline
        v.showsFullScreenToggleButton = false
        return v
    }
    func updateNSView(_ v: AVPlayerView, context: Context) { v.player = player }
}

// MARK: - Class notes

/// Notes linked to one class, with "New Note" (creates it for this class and opens it in Notes).
struct ClassNotesList: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let course: Course
    var openNote: (Int) -> Void
    @State private var notes: [NoteSummary] = []
    @State private var loaded = false
    @State private var error: String?
    @State private var retry: (() -> Void)?
    @State private var creating = false

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack {
                Spacer()
                Button { Task { await create() } } label: { LoadingLabel(title: "New Note", icon: "plus", loading: creating) }
                    .disabled(creating)
            }
            if !loaded {
                if let error {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load the notes for this class",
                               message: error, actionTitle: "Try Again") { Task { await load() } }
                } else {
                    LoadingState(text: "Loading notes…")
                }
            } else {
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                if notes.isEmpty {
                    EmptyState(icon: "note.text", title: "No notes for this class",
                               message: "Notes you create here are linked to \(course.name) and also appear in Notes.")
                } else {
                    VStack(spacing: 0) {
                        ForEach(notes) { n in
                            Button { openNote(n.id) } label: {
                                HStack(spacing: Space.md) {
                                    Image(systemName: "note.text").foregroundStyle(.secondary).frame(width: IconSize.large)
                                        .accessibilityHidden(true)
                                    VStack(alignment: .leading, spacing: Space.xxs) {
                                        Text(n.title).foregroundStyle(Theme.textPrimary).lineLimit(1)
                                        Text(n.preview).font(.captionText).foregroundStyle(.secondary).lineLimit(1)
                                    }
                                    Spacer()
                                    Image(systemName: "chevron.right").font(.captionText).foregroundStyle(Theme.textMuted)
                                        .accessibilityHidden(true)
                                }
                                .padding(.vertical, Space.sm)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.press)
                            .help(n.title)
                            .accessibilityHint("Opens in Notes")
                            if n.id != notes.last?.id { Divider() }
                        }
                    }
                }
            }
        }
        .task(id: "\(course.id)|\(events.dataVersion)") { await load() }
    }

    private func load() async {
        do {
            notes = try await api?.get("/notes", query: ["course_id": "\(course.id)"]) ?? []
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh the notes for this class. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func create() async {
        guard let api else { return }
        creating = true
        defer { creating = false }
        do {
            let n: Note = try await api.post("/notes", NoteInput(title: "\(course.name) notes", content: "", courseId: course.id))
            events.dataChanged()
            openNote(n.id)
        } catch {
            self.error = "Couldn’t create a note for this class. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await create() } }
        }
    }
}

// MARK: - Grade progression

struct GradeHistoryCard: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var courseId: Int? = nil  // nil: every class, filtered by term and class
    @State private var data: GradeHistory?
    @State private var terms: [Int: Term] = [:]   // course id → its term
    @State private var term: Term?
    @State private var filter: Int?
    @State private var error: String?

    /// Terms that have grades, newest first (real seasons first, then other Canvas terms like "Default Term").
    private var termOptions: [Term] { Self.options(data?.courses ?? [], terms) }

    static func options(_ courses: [CourseGradeHistory], _ terms: [Int: Term]) -> [Term] {
        let all = Set(courses.compactMap { terms[$0.courseId] })
        return all.filter { $0.season != nil }.sorted(by: >) + all.filter { $0.season == nil }.sorted { $0.raw < $1.raw }
    }

    /// The newest real term (e.g. this quarter) with enough grades to draw a line.
    static func defaultTerm(_ courses: [CourseGradeHistory], _ terms: [Int: Term]) -> Term? {
        options(courses, terms).first { t in courses.contains { terms[$0.courseId] == t && $0.points.count >= 2 } }
    }

    var body: some View {
        Card(title: "Grade progression", icon: "chart.line.uptrend.xyaxis") {
            if let d = data {
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                }
                let inTerm = d.courses.filter { courseId != nil || term == nil || terms[$0.courseId] == term }
                let courses = inTerm.filter { courseId != nil || filter == nil || $0.courseId == filter }
                if courseId == nil && !d.courses.isEmpty {
                    HStack(spacing: Space.md) {
                        Picker("Term", selection: $term) {
                            Text("All terms").tag(Term?.none)
                            ForEach(termOptions, id: \.self) { Text($0.label).tag(Optional($0)) }
                        }
                        .fixedSize()
                        Picker("Class", selection: $filter) {
                            Text("All classes").tag(Int?.none)
                            ForEach(inTerm) { Text(GradesChart.shortName($0.course)).tag(Optional($0.courseId)) }
                        }
                        .fixedSize()
                        Spacer()
                    }
                    .onChange(of: term) { if let f = filter, !inTerm.contains(where: { $0.courseId == f }) { filter = nil } }
                }
                if courses.allSatisfy({ $0.points.count < 2 }) {
                    EmptyState(icon: "chart.line.uptrend.xyaxis", title: "Not enough grades yet",
                               message: "The graph appears once a class has at least two graded items (from Canvas or entered by you).")
                } else {
                    Chart {
                        ForEach(courses.filter { $0.points.count >= 2 }) { c in
                            ForEach(c.points, id: \.self) { p in
                                LineMark(x: .value("Date", p.date), y: .value("Grade", p.runningPercent))
                                    .foregroundStyle(by: .value("Class", GradesChart.shortName(c.course)))
                                    .interpolationMethod(.monotone)
                                if courses.count == 1 {
                                    PointMark(x: .value("Date", p.date), y: .value("Item", p.percent))
                                        .foregroundStyle(seriesColor(c, in: inTerm).opacity(0.6))
                                        .symbolSize(30)
                                }
                            }
                        }
                    }
                    .chartForegroundStyleScale(domain: inTerm.map { GradesChart.shortName($0.course) },
                                               range: inTerm.indices.map { EventColor.series($0) })
                    .chartYScale(domain: max(0, (courses.flatMap(\.points).map { min($0.runningPercent, courses.count == 1 ? $0.percent : 100) }.min() ?? 0) - 10)...100)
                    .chartYAxis { AxisMarks(position: .leading) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)%") } }
                    .frame(height: 220)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Grade progression")
                    .accessibilityValue(summary(courses))
                    Text(courses.count == 1 ? "Line: running total of points. Dots: each graded item. " + d.note : d.note)
                        .font(.captionText).foregroundStyle(.secondary)
                }
            } else if let error {
                EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your grade history",
                           message: error, actionTitle: "Try Again") { Task { await load() } }
            } else {
                LoadingState(text: "Loading grade history…")
            }
        }
        .task(id: "\(courseId ?? -1)|\(events.dataVersion)") { await load() }
    }

    private func seriesColor(_ c: CourseGradeHistory, in inTerm: [CourseGradeHistory]) -> Color {
        EventColor.series(inTerm.firstIndex { $0.courseId == c.courseId } ?? 0)
    }

    /// What VoiceOver reads for the chart: each class's latest running grade.
    private func summary(_ courses: [CourseGradeHistory]) -> String {
        courses.filter { $0.points.count >= 2 }.compactMap { c in
            c.points.last.map { "\(GradesChart.shortName(c.course)): \(String(format: "%.0f", $0.runningPercent))% after \(c.points.count) graded items" }
        }.joined(separator: "; ")
    }

    private func load() async {
        do {
            let history: GradeHistory? = try await api?.get("/academic/grades/history",
                                                             query: ["course_id": courseId.map(String.init)])
            if courseId == nil {
                let all: [Course] = (try? await api?.get("/courses", query: ["include_archived": "true"])) ?? []
                let map = Dictionary(all.map { ($0.id, Term($0.semester)) }, uniquingKeysWith: { a, _ in a })
                terms = map
                if term == nil { term = Self.defaultTerm(history?.courses ?? [], map) }
            }
            data = history
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = data == nil
                ? "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
                : "Couldn’t refresh your grade history. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
