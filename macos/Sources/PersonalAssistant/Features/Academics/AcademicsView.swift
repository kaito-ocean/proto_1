import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Academics: everything about school in one place — overview, classes (by term), assignments, study plan,
/// materials, lectures, flashcards and grades. Notes stay in their own section and also show on each class page.
struct AcademicsView: View {
    enum Tab: String, CaseIterable, Identifiable {
        case overview = "Overview", classes = "Classes", assignments = "Assignments", plan = "Study Plan",
             materials = "Materials", lectures = "Lectures", flashcards = "Flashcards", grades = "Grades"
        var id: String { rawValue }
    }
    var openNote: (Int) -> Void = { _ in }
    var startTab: Tab? = nil
    @AppStorage("academicsTab") private var tab: Tab = .overview

    var body: some View {
        VStack(spacing: 0) {
            PageActions { PageTabs(selection: $tab, tabs: Tab.allCases, label: "Academics section") }
            Group {
                switch tab {
                case .overview: AcademicOverviewTab()
                case .classes: ClassesTab(openNote: openNote)
                case .assignments: AllAssignmentsTab()
                case .plan: StudyPlanTab()
                case .materials: ScrollView { MaterialsList().padding(Layout.page) }
                case .lectures: ScrollView { LecturesList(openNote: openNote).padding(Layout.page) }
                case .flashcards: FlashcardsTab()
                case .grades: GradesTab()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .navigationTitle("Academics")
        .onAppear { if let startTab { tab = startTab } }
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
            VStack(alignment: .leading, spacing: Layout.gap) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if data == nil && error == nil { LoadingState() }
                if let d = data {
                    StatRow {
                        StatTile(value: "\(d.status.dueNext7Days)", label: "Due in 7 days", icon: "calendar.badge.clock")
                        StatTile(value: "\(d.status.overdue.count)", label: "Overdue", icon: "exclamationmark.triangle",
                                 color: Theme.danger, valueColor: d.status.overdue.isEmpty ? nil : Theme.danger)
                        StatTile(value: "\(d.status.flashcardsDue)", label: "Cards due", icon: "rectangle.on.rectangle.angled")
                        StatTile(value: String(format: "%.1f h", d.status.studyHoursThisWeek), label: "Studied this week",
                                 icon: "book")
                    }
                    GradeHistoryCard()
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
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                HStack {
                                    Text("\(i + 1). \(p.title)").fontWeight(.medium)
                                    if let c = p.course { Text(c).foregroundStyle(.secondary) }
                                    Spacer()
                                    Text(p.group).font(.caption).padding(.horizontal, Space.sm).padding(.vertical, Space.xxs)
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
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Label(r.risk, systemImage: r.severity == "high" ? "exclamationmark.octagon" : "exclamationmark.circle")
                                    .foregroundStyle(r.severity == "high" ? Theme.danger : Theme.warning)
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
            .padding(Layout.page)
        }
        .task(id: events.dataVersion) { await load() }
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
            VStack(alignment: .leading, spacing: Space.lg) {
                HStack {
                    Stepper("Plan the next \(days) day\(days == 1 ? "" : "s")", value: $days, in: 1...14)
                        .fixedSize()
                    Button(working ? "Planning…" : "Make Plan") { Task { await makePlan() } }.disabled(working)
                    Spacer()
                }
                Text("Sessions go into your free study hours (Settings → Scheduling), by priority, before each deadline. Nothing goes into your calendar until you press Add to Calendar.")
                    .font(.caption).foregroundStyle(.secondary)
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if let info { Text(info).foregroundStyle(Theme.success) }
                if let p = plan {
                    ForEach(p.shortfalls, id: \.self) { s in
                        Label("\(s.title): \(String(format: "%.1f", s.hoursShort)) h short before it's due (\(s.due ?? ""))",
                              systemImage: "exclamationmark.triangle").foregroundStyle(Theme.warning)
                    }
                    if p.sessions.isEmpty {
                        Text("No free study time or nothing to plan in \(p.window).").foregroundStyle(.secondary)
                    } else {
                        Card(title: "Proposed · \(p.window)", icon: "calendar.badge.plus") {
                            ForEach(p.sessions) { s in
                                VStack(alignment: .leading, spacing: Space.xxs) {
                                    Text("\(s.when)  \(s.title)")
                                    if let why = s.why { Text(why).font(.caption).foregroundStyle(.secondary) }
                                }
                            }
                        }
                        Button("Add \(p.sessions.count) Sessions to Calendar") { Task { await schedule() } }
                            .primaryAction().disabled(working || p.planId == nil)
                    }
                }
            }
            .padding(Layout.page)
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

// MARK: - Flashcards

private struct FlashcardsTab: View {
    @Environment(\.api) private var api
    @State private var due: AcadDue?
    @State private var index = 0
    @State private var revealed = false
    @State private var error: String?

    var body: some View {
        VStack(spacing: Space.lg) {
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if let d = due {
                Text("\(d.stats.cards) cards · \(d.stats.mastered) well known · \(d.stats.dueNow) due"
                     + (d.stats.accuracyLast30Days.map { " · \($0)% right (30 days)" } ?? ""))
                    .font(.caption).foregroundStyle(.secondary)
                if index < d.cards.count {
                    let c = d.cards[index]
                    VStack(alignment: .leading, spacing: Space.md) {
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
                    .padding(Space.xl).frame(maxWidth: 620, alignment: .leading)
                    .cardBackground()
                    if revealed {
                        HStack {
                            gradeButton("Again", 1, Theme.danger)
                            gradeButton("Hard", 3, Theme.warning)
                            gradeButton("Good", 4, Theme.info)
                            gradeButton("Easy", 5, Theme.success)
                        }
                    } else {
                        Button("Show Answer") { revealed = true }.keyboardShortcut(.space, modifiers: []).primaryAction()
                    }
                } else {
                    EmptyState(icon: "checkmark.seal", title: "No cards due", message: "Make flashcards by asking the assistant, e.g. “make 10 flashcards on chapter 5”.")
                }
            } else {
                ProgressView()
            }
        }
        .padding(Space.xl)
        .frame(maxWidth: .infinity)
        .task { await load() }
    }

    private func gradeButton(_ title: String, _ grade: Int, _ color: Color) -> some View {
        Button(title) { Task { await review(grade) } }.tint(color).primaryAction()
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
            VStack(alignment: .leading, spacing: Space.lg) {
                if let error { ErrorBanner(message: error) { self.error = nil } }
                GradeHistoryCard()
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
                                    if !c.confirmed { Text("from syllabus, unconfirmed").font(.caption).foregroundStyle(Theme.warning) }
                                    Spacer()
                                    Text(c.percent.map { String(format: "%.1f%%", $0) } ?? "—").monospacedDigit()
                                }.font(.callout)
                            }
                            if let w = g.warning { Text(w).font(.caption).foregroundStyle(Theme.warning) }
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
                            if let need = r.needInformation { Text(need).foregroundStyle(Theme.warning) }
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
            .padding(Layout.page)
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
