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
    @State private var filter: Int?
    @State private var uploadCourse: Int?
    @State private var category = "lecture_notes"
    @State private var uploading: String?
    @State private var error: String?
    @State private var deleting: AcadDocument?
    @State private var opening: AcadDocument?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack(spacing: Space.sm) {
                if courseId == nil { CoursePicker(courses: courses, selection: $filter, noneLabel: "All classes") }
                Spacer()
                Picker("Type", selection: $category) {
                    ForEach(docCategories, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ").capitalized).tag($0) }
                }
                .fixedSize()
                .help("Type for files you add")
                Button { pickFiles() } label: { Label(uploading.map { "Adding \($0)…" } ?? "Add files", systemImage: "plus") }
                    .disabled(uploading != nil)
                    .help("PDF, Word, PowerPoint, Excel, text, Markdown, or photos/scans of notes")
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            let shown = docs.filter { courseId != nil || filter == nil || $0.courseId == filter }
            if shown.isEmpty {
                EmptyState(icon: "doc.on.doc", title: "No materials yet",
                           message: "Add syllabuses, slides and notes. You can open them here and ask the assistant about them.")
            } else {
                VStack(spacing: 0) {
                    ForEach(shown) { d in
                        row(d)
                        if d.id != shown.last?.id { Divider() }
                    }
                }
            }
        }
        .task(id: "\(courseId ?? -1)|\(events.dataVersion)") { await load(); await pollWhileProcessing() }
        .sheet(item: $opening) { DocumentViewer(document: $0) }
        .confirmDelete($deleting, title: { "Delete “\($0.title)”?" },
                       message: "The file and its search index are removed from sudoAI.") { d in Task { await delete(d) } }
    }

    private func row(_ d: AcadDocument) -> some View {
        HStack(spacing: Space.md) {
            Image(systemName: icon(d)).foregroundStyle(d.category == "syllabus" ? Theme.accent : .secondary).frame(width: 20)
            VStack(alignment: .leading, spacing: Space.xxs) {
                (Text(d.title) + Text(d.version.map { $0 > 1 ? "  v\($0)" : "" } ?? "").foregroundColor(.secondary)).lineLimit(1)
                Text([courseId == nil ? (d.course ?? "No class") : nil, d.category.replacingOccurrences(of: "_", with: " ").capitalized,
                      d.pages.map { "\($0) pages" }].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if d.status != "indexed" {
                Text(d.status == "failed" ? (d.error ?? "failed") : "Reading…").font(.caption)
                    .foregroundStyle(d.status == "failed" ? Theme.danger : .secondary).lineLimit(1)
            }
            Button("Open") { opening = d }
            IconButton(icon: "trash", help: "Delete") { deleting = d }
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
        do { docs = try await api?.get("/academic/documents", query: ["course_id": courseId.map(String.init)]) ?? [] }
        catch is CancellationError {} catch { self.error = error.localizedDescription }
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
                } catch { self.error = "\(url.lastPathComponent): \(error.localizedDescription)" }
            }
            uploading = nil
            await load()
            await pollWhileProcessing()
        }
    }

    private func delete(_ d: AcadDocument) async {
        struct R: Decodable { let deleted: String }
        do { let _: R = try await api!.deleting("/academic/documents/\(d.id)") } catch { self.error = error.localizedDescription }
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
    @State private var filter: Int?
    @State private var uploading = false
    @State private var opening: AcadLecture?
    @State private var deleting: AcadLecture?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack(spacing: Space.sm) {
                if courseId == nil { CoursePicker(courses: courses, selection: $filter, noneLabel: "All classes") }
                Spacer()
                Button { pick() } label: { Label(uploading ? "Adding…" : "Add recording", systemImage: "plus") }
                    .disabled(uploading)
                    .help("Transcribed on this Mac, then summarised. Only record lectures you're allowed to record.")
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            let shown = lectures.filter { courseId != nil || filter == nil || $0.courseId == filter }
            if shown.isEmpty {
                EmptyState(icon: "waveform", title: "No lecture recordings",
                           message: "Add a recording to get a searchable transcript and lecture notes.")
            } else {
                VStack(spacing: 0) {
                    ForEach(shown) { l in
                        row(l)
                        if l.id != shown.last?.id { Divider() }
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
            Image(systemName: "waveform").foregroundStyle(Theme.accent).frame(width: 20)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(l.title).lineLimit(1)
                Text([courseId == nil ? courses.first { $0.id == l.courseId }?.name : nil, l.recordedOn, l.length]
                    .compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            switch l.status {
            case "done": EmptyView()
            case "failed": Text(l.error ?? "Failed").font(.caption).foregroundStyle(Theme.danger).lineLimit(1)
            default:
                ProgressView(value: Double(l.progressPercent), total: 100).frame(width: 90)
                Text(l.status.capitalized).font(.caption).foregroundStyle(.secondary)
            }
            Button("Open") { opening = l }
            IconButton(icon: "trash", help: "Delete recording") { deleting = l }
        }
        .padding(.vertical, Space.sm)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { opening = l }
    }

    private func load() async {
        courses = (try? await api?.get("/courses", query: ["include_archived": "true"])) ?? []
        do { lectures = try await api?.get("/academic/lectures", query: ["course_id": courseId.map(String.init)]) ?? [] }
        catch is CancellationError {} catch { self.error = error.localizedDescription }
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
            } catch { self.error = error.localizedDescription }
            await load()
            await poll()
        }
    }

    private func delete(_ l: AcadLecture) async {
        struct R: Decodable { let deleted: String }
        do { let _: R = try await api!.deleting("/academic/lectures/\(l.id)") } catch { self.error = error.localizedDescription }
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
    @State private var error: String?
    @State private var info: String?

    private var changed: Bool {
        title != lecture.title || notes != (lecture.summary ?? "") || courseId != lecture.courseId
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: Space.md) {
                TextField("Title", text: $title).textFieldStyle(.plain).font(.title3.weight(.semibold))
                Spacer()
                CoursePicker(courses: courses, selection: $courseId)
            }
            .padding(.horizontal, Space.lg).padding(.top, Space.lg).padding(.bottom, Space.sm)
            if let player {
                AudioPlayerView(player: player).frame(height: 44).padding(.horizontal, Space.lg)
            } else if lecture.hasAudio == false {
                Text("The recording file is missing.").font(.caption).foregroundStyle(.secondary).padding(.horizontal, Space.lg)
            }
            HStack {
                Text("Lecture notes").font(.headline)
                if lecture.status != "done" { Text("· still \(lecture.status)").font(.caption).foregroundStyle(.secondary) }
                Spacer()
                Picker("Mode", selection: $editing) {
                    Text("Read").tag(false)
                    Text("Edit").tag(true)
                }
                .pickerStyle(.segmented).labelsHidden().fixedSize()
            }
            .padding(.horizontal, Space.lg).padding(.top, Space.md)
            Group {
                if editing {
                    TextEditor(text: $notes).font(.body.monospaced()).scrollContentBackground(.hidden)
                        .padding(Space.sm)
                        .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: Layout.smallRadius))
                } else if notes.isEmpty {
                    EmptyState(icon: "text.alignleft", title: "No notes yet",
                               message: lecture.status == "done" ? "Switch to Edit to write some." : "Notes appear after the recording is processed.")
                } else {
                    ScrollView { MarkdownView(text: notes).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, Space.xs) }
                }
            }
            .padding(.horizontal, Space.lg).padding(.vertical, Space.sm)
            .frame(maxHeight: .infinity)
            if let error { ErrorBanner(message: error) { self.error = nil }.padding(.horizontal, Space.lg) }
            if let info { Text(info).font(.caption).foregroundStyle(Theme.success).padding(.horizontal, Space.lg) }
            Divider()
            HStack {
                Button("Delete recording…", role: .destructive) { confirmDelete = true }
                Button { Task { await saveAsNote() } } label: { Label("Save as note", systemImage: "note.text.badge.plus") }
                    .disabled(notes.isEmpty)
                    .help("Copy these notes into Notes (linked to the class) to keep or extend them")
                Spacer()
                Button("Close") { if changed { confirmDiscard = true } else { dismiss() } }
                    .keyboardShortcut(.cancelAction)
                Button(saving ? "Saving…" : "Save") { Task { await save() } }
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
        guard let data = try? await api.data("/academic/lectures/\(lecture.id)/audio") else { return }
        let dir = FileManager.default.temporaryDirectory.appending(path: "sudoAI-lectures", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let url = dir.appending(path: "lecture-\(lecture.id).m4a")
        guard (try? data.write(to: url, options: .atomic)) != nil else { return }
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
        } catch { self.error = error.localizedDescription }
    }

    private func saveAsNote() async {
        guard let api else { return }
        do {
            let n: Note = try await api.post("/notes", NoteInput(title: title, content: notes, courseId: courseId, lecture: title))
            events.dataChanged()
            info = "Saved to Notes."
            _ = n
        } catch { self.error = error.localizedDescription }
    }

    private func delete() async {
        struct R: Decodable { let deleted: String }
        do {
            let _: R = try await api!.deleting("/academic/lectures/\(lecture.id)")
            onChanged()
            dismiss()
        } catch { self.error = error.localizedDescription }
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

/// Notes linked to one class, with "New note" (creates it for this class and opens it in Notes).
struct ClassNotesList: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let course: Course
    var openNote: (Int) -> Void
    @State private var notes: [NoteSummary] = []
    @State private var error: String?
    @State private var creating = false

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            HStack {
                Spacer()
                Button { Task { await create() } } label: { Label(creating ? "Creating…" : "New note", systemImage: "plus") }
                    .disabled(creating)
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if notes.isEmpty {
                EmptyState(icon: "note.text", title: "No notes for this class",
                           message: "Notes you create here are linked to \(course.name) and also appear in Notes.")
            } else {
                VStack(spacing: 0) {
                    ForEach(notes) { n in
                        Button { openNote(n.id) } label: {
                            HStack {
                                Image(systemName: "note.text").foregroundStyle(.secondary).frame(width: 20)
                                VStack(alignment: .leading, spacing: Space.xxs) {
                                    Text(n.title).foregroundStyle(.primary)
                                    Text(n.preview).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                }
                                Spacer()
                                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
                            }
                            .padding(.vertical, Space.sm)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        if n.id != notes.last?.id { Divider() }
                    }
                }
            }
        }
        .task(id: "\(course.id)|\(events.dataVersion)") { await load() }
    }

    private func load() async {
        do { notes = try await api?.get("/notes", query: ["course_id": "\(course.id)"]) ?? [] }
        catch is CancellationError {} catch { self.error = error.localizedDescription }
    }

    private func create() async {
        guard let api else { return }
        creating = true
        defer { creating = false }
        do {
            let n: Note = try await api.post("/notes", NoteInput(title: "\(course.name) notes", content: "", courseId: course.id))
            events.dataChanged()
            openNote(n.id)
        } catch { self.error = error.localizedDescription }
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
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if let d = data {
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
                                        .foregroundStyle(.secondary.opacity(0.6))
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
                    Text(courses.count == 1 ? "Line: running total of points. Dots: each graded item. " + d.note : d.note)
                        .font(.caption).foregroundStyle(.secondary)
                }
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .task(id: "\(courseId ?? -1)|\(events.dataVersion)") {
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
            }
            catch is CancellationError {} catch { self.error = error.localizedDescription }
        }
    }
}
