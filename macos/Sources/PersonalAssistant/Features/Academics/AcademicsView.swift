import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Academics: overview, study plan, materials, lectures, flashcards and grades (the Academic Intelligence System).
struct AcademicsView: View {
    enum Tab: String, CaseIterable, Identifiable {
        case overview = "Overview", plan = "Study Plan", materials = "Materials", lectures = "Lectures",
             flashcards = "Flashcards", grades = "Grades"
        var id: String { rawValue }
    }
    @AppStorage("academicsTab") private var tab: Tab = .overview

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $tab) {
                ForEach(Tab.allCases) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding([.horizontal, .top], 20)
            .padding(.bottom, 8)
            Group {
                switch tab {
                case .overview: AcademicOverviewTab()
                case .plan: StudyPlanTab()
                case .materials: MaterialsTab()
                case .lectures: LecturesTab()
                case .flashcards: FlashcardsTab()
                case .grades: GradesTab()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .navigationTitle("Academics")
    }
}

// MARK: - Overview

private struct AcademicOverviewTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var data: AcadOverview?
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let d = data {
                    HStack(spacing: 12) {
                        stat("\(d.status.dueNext7Days)", "due in 7 days")
                        stat("\(d.status.overdue.count)", "overdue", warn: !d.status.overdue.isEmpty)
                        stat("\(d.status.flashcardsDue)", "cards due")
                        stat(String(format: "%.1f h", d.status.studyHoursThisWeek), "studied this week")
                    }
                    Card(title: "Today · \(d.today.date)", icon: "sun.max") {
                        if d.today.schedule.isEmpty && d.today.deadlines.isEmpty && d.today.studySessions.isEmpty {
                            Text("Nothing scheduled or due.").foregroundStyle(.secondary)
                        }
                        ForEach(d.today.schedule, id: \.self) { Text($0) }
                        ForEach(d.today.deadlines) { Label("\($0.title) — \($0.due ?? "")", systemImage: "flag") }
                        ForEach(d.today.studySessions) { Label("\($0.when) \($0.title)", systemImage: "book") }
                    }
                    Card(title: "Priorities", icon: "list.number") {
                        if d.priorities.isEmpty { Text("Nothing open. 🎉").foregroundStyle(.secondary) }
                        ForEach(Array(d.priorities.enumerated()), id: \.element.id) { i, p in
                            VStack(alignment: .leading, spacing: 2) {
                                HStack {
                                    Text("\(i + 1). \(p.title)").fontWeight(.medium)
                                    if let c = p.course { Text(c).foregroundStyle(.secondary) }
                                    Spacer()
                                    Text(p.group).font(.caption).padding(.horizontal, 6).padding(.vertical, 2)
                                        .background(.quaternary, in: Capsule())
                                    Text(String(format: "%.0f", p.score)).monospacedDigit().foregroundStyle(.secondary)
                                }
                                Text(p.why).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Card(title: "Risks · \(d.risks.fallingBehind)", icon: "exclamationmark.triangle") {
                        if d.risks.risks.isEmpty { Text("No signs of falling behind.").foregroundStyle(.secondary) }
                        ForEach(d.risks.risks, id: \.self) { r in
                            VStack(alignment: .leading, spacing: 2) {
                                Label(r.risk, systemImage: r.severity == "high" ? "exclamationmark.octagon" : "exclamationmark.circle")
                                    .foregroundStyle(r.severity == "high" ? .red : .orange)
                                Text(r.evidence.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        Text(d.risks.coverage).font(.caption2).foregroundStyle(.tertiary)
                    }
                    if !d.jobs.isEmpty {
                        Card(title: "Working in the background", icon: "gearshape.2") {
                            ForEach(d.jobs, id: \.self) { j in
                                HStack {
                                    Text(j.kind.replacingOccurrences(of: "_", with: " ").capitalized)
                                    ProgressView(value: j.progress).frame(width: 120)
                                    Text(j.message ?? j.status).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                } else {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
            .padding(20)
        }
        .task(id: events.dataVersion) { await load() }
    }

    private func stat(_ value: String, _ label: String, warn: Bool = false) -> some View {
        VStack(alignment: .leading) {
            Text(value).font(.title2.weight(.semibold)).monospacedDigit().foregroundStyle(warn ? .red : .primary)
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.background, in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.line))
    }

    private func load() async {
        do { data = try await api?.get("/academic/overview") } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Study plan

private struct StudyPlanTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var days = 7
    @State private var plan: AcadPlan?
    @State private var working = false
    @State private var info: String?
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Stepper("Plan the next \(days) day\(days == 1 ? "" : "s")", value: $days, in: 1...14)
                        .fixedSize()
                    Button(working ? "Planning…" : "Make Plan") { Task { await makePlan() } }.disabled(working)
                    Spacer()
                }
                Text("Sessions go into your free study hours (Settings → Scheduling), by priority, before each deadline. Nothing goes into your calendar until you press Add to Calendar.")
                    .font(.caption).foregroundStyle(.secondary)
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let info { Text(info).foregroundStyle(.green) }
                if let p = plan {
                    ForEach(p.shortfalls, id: \.self) { s in
                        Label("\(s.title): \(String(format: "%.1f", s.hoursShort)) h short before it's due (\(s.due ?? ""))",
                              systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
                    }
                    if p.sessions.isEmpty {
                        Text("No free study time or nothing to plan in \(p.window).").foregroundStyle(.secondary)
                    } else {
                        Card(title: "Proposed · \(p.window)", icon: "calendar.badge.plus") {
                            ForEach(p.sessions) { s in
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("\(s.when)  \(s.title)")
                                    if let why = s.why { Text(why).font(.caption).foregroundStyle(.secondary) }
                                }
                            }
                        }
                        Button("Add \(p.sessions.count) Sessions to Calendar") { Task { await schedule() } }
                            .buttonStyle(.borderedProminent).disabled(working || p.planId == nil)
                    }
                }
            }
            .padding(20)
        }
    }

    private func makePlan() async {
        struct Body: Encodable { let days: Int }
        working = true
        defer { working = false }
        info = nil
        do { plan = try await api?.post("/academic/plan", Body(days: days)) } catch { self.error = error.localizedDescription }
    }

    private func schedule() async {
        guard let id = plan?.planId else { return }
        working = true
        defer { working = false }
        do {
            let r: AcadScheduled = try await api!.post("/academic/plan/\(id)/schedule", [String: String]())
            info = "Added \(r.addedToCalendar.count) sessions to your \(r.calendar)."
            plan = nil
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Materials

private let docCategories = ["lecture_notes", "slides", "textbook", "homework", "study_guide", "exam_review", "paper",
                             "notes", "syllabus", "other"]

private struct CoursePicker: View {
    let courses: [Course]
    @Binding var selection: Int?
    var body: some View {
        Picker("Course", selection: $selection) {
            Text("No course").tag(Int?.none)
            ForEach(courses) { Text($0.name).tag(Optional($0.id)) }
        }
        .fixedSize()
    }
}

private struct MaterialsTab: View {
    @Environment(\.api) private var api
    @State private var docs: [AcadDocument] = []
    @State private var courses: [Course] = []
    @State private var courseId: Int?
    @State private var category = "lecture_notes"
    @State private var uploading: String?
    @State private var error: String?
    @State private var deleting: AcadDocument?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                CoursePicker(courses: courses, selection: $courseId)
                Picker("Type", selection: $category) {
                    ForEach(docCategories, id: \.self) { Text($0.replacingOccurrences(of: "_", with: " ").capitalized).tag($0) }
                }.fixedSize()
                Button(uploading.map { "Adding \($0)…" } ?? "Add Files…") { pickFiles() }.disabled(uploading != nil)
                Spacer()
            }
            Text("PDF, Word, PowerPoint, Excel, text, Markdown, and photos or scans of notes (read on this Mac). Ask the assistant about them, or make flashcards and quizzes.")
                .font(.caption).foregroundStyle(.secondary)
            if let error { ErrorBanner(message: error) { self.error = nil } }
            List(docs) { d in
                HStack {
                    Image(systemName: icon(d)).foregroundStyle(.secondary)
                    VStack(alignment: .leading) {
                        Text(d.title) + Text(d.version.map { $0 > 1 ? "  v\($0)" : "" } ?? "").foregroundColor(.secondary)
                        Text([d.course ?? "No course", d.category.replacingOccurrences(of: "_", with: " "),
                              d.pages.map { "\($0) pages" }].compactMap { $0 }.joined(separator: " · "))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if d.status != "indexed" {
                        Text(d.status == "failed" ? (d.error ?? "failed") : "reading…").font(.caption)
                            .foregroundStyle(d.status == "failed" ? .red : .secondary).lineLimit(2)
                    }
                    Button(role: .destructive) { deleting = d } label: { Image(systemName: "trash") }.buttonStyle(.borderless)
                }
            }
        }
        .padding(20)
        .task { await load(); await pollWhileProcessing() }
        .confirmationDialog("Delete “\(deleting?.title ?? "")”?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
            Button("Delete", role: .destructive) { Task { await delete() } }
        } message: { Text("The file and its search index are removed from sudoAI.") }
    }

    private func icon(_ d: AcadDocument) -> String {
        switch d.category {
        case "slides": "rectangle.on.rectangle"
        case "textbook": "book"
        case "syllabus": "list.bullet.rectangle"
        case "transcript": "waveform"
        default: "doc.text"
        }
    }

    private func load() async {
        courses = (try? await api?.get("/courses")) ?? []
        do { docs = try await api?.get("/academic/documents") ?? [] } catch { self.error = error.localizedDescription }
    }

    private func pollWhileProcessing() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(4))
            if docs.contains(where: { $0.status == "pending" }) { await load() }
        }
    }

    private func pickFiles() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = [.pdf, .plainText, .image, .presentation, .spreadsheet, .rtf, .html, .data]
        guard panel.runModal() == .OK else { return }
        let urls = panel.urls
        Task {
            for url in urls {
                uploading = url.lastPathComponent
                do {
                    let data = try Data(contentsOf: url)
                    let _: AcadDocument = try await api!.upload("/academic/documents", data: data, filename: url.lastPathComponent,
                                                                query: ["course_id": courseId.map(String.init), "category": category])
                } catch { self.error = "\(url.lastPathComponent): \(error.localizedDescription)" }
            }
            uploading = nil
            await load()
        }
    }

    private func delete() async {
        guard let d = deleting else { return }
        struct R: Decodable { let deleted: String }
        do { let _: R = try await api!.deleting("/academic/documents/\(d.id)") } catch { self.error = error.localizedDescription }
        deleting = nil
        await load()
    }
}

// MARK: - Lectures

private struct LecturesTab: View {
    @Environment(\.api) private var api
    @State private var lectures: [AcadLecture] = []
    @State private var courses: [Course] = []
    @State private var courseId: Int?
    @State private var uploading = false
    @State private var expanded: Int?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                CoursePicker(courses: courses, selection: $courseId)
                Button(uploading ? "Adding…" : "Add Recording…") { pick() }.disabled(uploading)
                Spacer()
            }
            Text("Transcribed on this Mac with Whisper (about half the recording's length), then summarised. Only record lectures you're allowed to record.")
                .font(.caption).foregroundStyle(.secondary)
            if let error { ErrorBanner(message: error) { self.error = nil } }
            List(lectures) { l in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: "waveform")
                        Text(l.title).fontWeight(.medium)
                        if let len = l.length { Text(len).foregroundStyle(.secondary) }
                        Spacer()
                        if l.status == "done" {
                            Button(expanded == l.id ? "Hide notes" : "Show notes") { expanded = expanded == l.id ? nil : l.id }
                                .buttonStyle(.borderless)
                        } else if l.status == "failed" {
                            Text(l.error ?? "failed").font(.caption).foregroundStyle(.red)
                        } else {
                            ProgressView(value: Double(l.progressPercent), total: 100).frame(width: 100)
                            Text(l.status).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if expanded == l.id, let s = l.summary { MarkdownView(text: s).padding(.leading, 24) }
                }
            }
        }
        .padding(20)
        .task { await load(); await poll() }
    }

    private func load() async {
        courses = (try? await api?.get("/courses")) ?? []
        do { lectures = try await api?.get("/academic/lectures") ?? [] } catch { self.error = error.localizedDescription }
    }

    private func poll() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(5))
            if lectures.contains(where: { !["done", "failed"].contains($0.status) }) { await load() }
        }
    }

    private func pick() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.audio, .movie, .mpeg4Movie, .mpeg4Audio, .mp3, .wav]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        uploading = true
        Task {
            defer { uploading = false }
            do {
                let data = try Data(contentsOf: url)
                let _: AcadLecture = try await api!.upload("/academic/lectures", data: data, filename: url.lastPathComponent,
                                                           query: ["course_id": courseId.map(String.init),
                                                                   "title": url.deletingPathExtension().lastPathComponent])
            } catch { self.error = error.localizedDescription }
            await load()
        }
    }
}

// MARK: - Flashcards

private struct FlashcardsTab: View {
    @Environment(\.api) private var api
    @State private var due: AcadDue?
    @State private var index = 0
    @State private var revealed = false
    @State private var error: String?

    var body: some View {
        VStack(spacing: 16) {
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if let d = due {
                Text("\(d.stats.cards) cards · \(d.stats.mastered) well known · \(d.stats.dueNow) due"
                     + (d.stats.accuracyLast30Days.map { " · \($0)% right (30 days)" } ?? ""))
                    .font(.caption).foregroundStyle(.secondary)
                if index < d.cards.count {
                    let c = d.cards[index]
                    VStack(alignment: .leading, spacing: 12) {
                        Text(c.deck).font(.caption).foregroundStyle(.secondary)
                        Text(c.front).font(.title3.weight(.medium))
                        if let choices = c.choices {
                            ForEach(Array(choices.enumerated()), id: \.offset) { i, ch in Text("\(["A", "B", "C", "D"][min(i, 3)]). \(ch)") }
                        }
                        if revealed {
                            Divider()
                            Text(c.back ?? "").font(.title3)
                            if let s = c.source { Text(s).font(.caption).foregroundStyle(.secondary) }
                        }
                    }
                    .padding(24).frame(maxWidth: 620, alignment: .leading)
                    .background(Theme.background, in: RoundedRectangle(cornerRadius: 14))
                    .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Theme.line))
                    if revealed {
                        HStack {
                            gradeButton("Again", 1, .red)
                            gradeButton("Hard", 3, .orange)
                            gradeButton("Good", 4, .blue)
                            gradeButton("Easy", 5, .green)
                        }
                    } else {
                        Button("Show Answer") { revealed = true }.keyboardShortcut(.space, modifiers: []).buttonStyle(.borderedProminent)
                    }
                } else {
                    ContentUnavailableView("No cards due", systemImage: "checkmark.seal",
                                           description: Text("Make flashcards by asking the assistant, e.g. “make 10 flashcards on chapter 5”."))
                }
            } else {
                ProgressView()
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity)
        .task { await load() }
    }

    private func gradeButton(_ title: String, _ grade: Int, _ color: Color) -> some View {
        Button(title) { Task { await review(grade) } }.tint(color).buttonStyle(.borderedProminent)
    }

    private func load() async {
        do { due = try await api?.get("/academic/flashcards/due"); index = 0; revealed = false }
        catch { self.error = error.localizedDescription }
    }

    private func review(_ grade: Int) async {
        guard let d = due, index < d.cards.count else { return }
        struct Body: Encodable { let grade: Int }
        struct R: Decodable { let nextReviewInDays: Double }
        do {
            let _: R = try await api!.post("/academic/flashcards/\(d.cards[index].id)/review", Body(grade: grade))
            index += 1
            revealed = false
        } catch { self.error = error.localizedDescription }
    }
}

// MARK: - Grades

private struct GradesTab: View {
    @Environment(\.api) private var api
    @State private var data: AcadGrades?
    @State private var courseId: Int?
    @State private var target = "A"
    @State private var item = "Final"
    @State private var result: AcadRequired?
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let d = data {
                    Card(title: "Projected GPA: " + (d.gpa.thisSemester.projectedGpa.map { String(format: "%.2f", $0) } ?? "—"),
                         icon: "graduationcap") {
                        ForEach(d.gpa.thisSemester.courses, id: \.self) { r in
                            Text("\(r.course): \(r.letter) · \(String(format: "%g", r.credits)) credits").font(.callout)
                        }
                        if let cum = d.gpa.projectedCumulativeGpa { Text("Cumulative (projected): \(String(format: "%.2f", cum))") }
                        if !d.gpa.leftOut.isEmpty { Text("Left out: " + d.gpa.leftOut.joined(separator: "; ")).font(.caption).foregroundStyle(.secondary) }
                        Text(d.gpa.note).font(.caption2).foregroundStyle(.tertiary)
                    }
                    ForEach(d.courses) { g in
                        Card(title: g.course, icon: "book.closed") {
                            if let c = g.canvasCurrentScore {
                                Text("Canvas: \(String(format: "%g", c.percent))% \(c.grade ?? "")  (official)")
                            }
                            if let p = g.currentPercent {
                                Text("Weighted: \(String(format: "%.1f", p))% (\(g.currentLetter ?? ""))")
                            } else if let p = g.pointsPercent {
                                Text("Points: \(String(format: "%.1f", p))% — weights unknown").foregroundStyle(.secondary)
                            } else if g.canvasCurrentScore == nil {
                                Text("No grades yet").foregroundStyle(.secondary)
                            }
                            ForEach(g.categories ?? [], id: \.self) { c in
                                HStack {
                                    Text("\(c.category) · \(String(format: "%g", c.weight))%")
                                    if !c.confirmed { Text("from syllabus, unconfirmed").font(.caption).foregroundStyle(.orange) }
                                    Spacer()
                                    Text(c.percent.map { String(format: "%.1f%%", $0) } ?? "—").monospacedDigit()
                                }.font(.callout)
                            }
                            if let w = g.warning { Text(w).font(.caption).foregroundStyle(.orange) }
                        }
                    }
                    Card(title: "What do I need?", icon: "function") {
                        HStack {
                            Picker("Course", selection: $courseId) {
                                Text("Choose").tag(Int?.none)
                                ForEach(d.courses) { Text($0.course).tag(Optional($0.courseId)) }
                            }.fixedSize()
                            TextField("Target", text: $target).frame(width: 60)
                            Text("on")
                            TextField("Item", text: $item).frame(width: 100)
                            Button("Calculate") { Task { await required() } }.disabled(courseId == nil)
                        }
                        if let r = result {
                            if let need = r.needInformation { Text(need).foregroundStyle(.orange) }
                            if let v = r.verdict { Text(v).font(.headline) }
                            if let f = r.formula { Text(f).font(.caption).foregroundStyle(.secondary).textSelection(.enabled) }
                            ForEach(r.assumptions ?? [], id: \.self) { Text("• " + $0).font(.caption) }
                        }
                        Text("Set weights, credits or grades by telling the assistant, e.g. “finance is homework 30%, midterm 30%, final 40%”.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } else {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
            .padding(20)
        }
        .task { await load() }
    }

    private func load() async {
        do { data = try await api?.get("/academic/grades") } catch { self.error = error.localizedDescription }
    }

    private func required() async {
        guard let cid = courseId else { return }
        struct Body: Encodable { let courseId: Int; let target: String; let item: String }
        do { result = try await api?.post("/academic/grades/required", Body(courseId: cid, target: target, item: item)) }
        catch { self.error = error.localizedDescription }
    }
}
