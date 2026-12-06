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
                if let d = data {
                    if let error {
                        ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    }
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
                        ForEach(d.today.deadlines) { w in
                            Label([w.title, w.due].compactMap { $0 }.joined(separator: " — "), systemImage: "flag")
                        }
                        ForEach(d.today.studySessions) { Label("\($0.when) \($0.title)", systemImage: "book") }
                    }
                    Card(title: "Priorities", icon: "list.number") {
                        if d.priorities.isEmpty { Text("Nothing open.").foregroundStyle(.secondary) }
                        ForEach(Array(d.priorities.enumerated()), id: \.element.id) { i, p in
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                                    Text("\(i + 1). \(p.title)").font(.rowTitle)
                                    if let c = p.course { Text(c).foregroundStyle(.secondary).lineLimit(1) }
                                    Spacer(minLength: Space.sm)
                                    Text(p.group).font(.captionText).foregroundStyle(Theme.textSecondary)
                                        .padding(.horizontal, Space.sm).padding(.vertical, Space.xxs)
                                        .background(Theme.surfaceSecondary, in: Capsule())
                                    Text(String(format: "%.0f", p.score)).font(.metricSmall).foregroundStyle(.secondary)
                                        .accessibilityLabel("Priority score \(String(format: "%.0f", p.score))")
                                }
                                Text(p.why).font(.captionText).foregroundStyle(.secondary)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                    Card(title: "Risks · \(d.risks.fallingBehind)", icon: "exclamationmark.triangle") {
                        if d.risks.risks.isEmpty { Text("No signs of falling behind.").foregroundStyle(.secondary) }
                        ForEach(d.risks.risks, id: \.self) { r in
                            let high = r.severity == "high"
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Label(r.risk, systemImage: high ? "exclamationmark.octagon" : "exclamationmark.circle")
                                    .foregroundStyle(high ? Theme.danger : Theme.warning)
                                Text(r.evidence.joined(separator: " · ")).font(.captionText).foregroundStyle(.secondary)
                            }
                            .accessibilityElement(children: .combine)
                            .accessibilityLabel("\(high ? "High" : "Some") risk: \(r.risk). \(r.evidence.joined(separator: ", "))")
                        }
                        Text(d.risks.coverage).font(.smallText).foregroundStyle(Theme.textMuted)
                    }
                    if !d.jobs.isEmpty {
                        Card(title: "Working in the background", icon: "gearshape.2") {
                            ForEach(d.jobs, id: \.self) { j in
                                let kind = j.kind.replacingOccurrences(of: "_", with: " ").capitalized
                                HStack(spacing: Space.md) {
                                    Text(kind)
                                    ProgressView(value: j.progress).frame(width: 120).accessibilityLabel(kind)
                                    Text(j.message ?? j.status).font(.captionText).foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                } else if let error {
                    Card {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your school overview",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    }
                } else {
                    LoadingState(text: "Loading your school overview…")
                }
            }
            .padding(Layout.page)
        }
        .task(id: events.dataVersion) { await load() }
    }

    private func load() async {
        do {
            data = try await api?.get("/academic/overview")
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = data == nil
                ? "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
                : "Couldn’t refresh the overview; showing what loaded earlier. Try again in a moment. (\(error.localizedDescription))"
        }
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
    @State private var retry: (() -> Void)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                HStack(spacing: Space.md) {
                    Stepper("Plan the next ^[\(days) day](inflect: true)", value: $days, in: 1...14)
                        .fixedSize()
                    Button { Task { await makePlan() } } label: { LoadingLabel(title: "Make Plan", loading: working) }
                        .disabled(working)
                    Spacer()
                }
                Text("Sessions go into your free study hours (Settings → Scheduling), by priority, before each deadline. Nothing goes into your calendar until you press Add to Calendar.")
                    .font(.captionText).foregroundStyle(.secondary)
                    .frame(maxWidth: Layout.readingWidth, alignment: .leading)
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                if let info {
                    Banner(message: info, icon: "checkmark.circle.fill", color: Theme.success) { self.info = nil }
                }
                if let p = plan {
                    ForEach(p.shortfalls, id: \.self) { s in
                        Label("\(s.title): \(String(format: "%.1f", s.hoursShort)) h short before it’s due"
                              + (s.due.map { " (\($0))" } ?? ""),
                              systemImage: "exclamationmark.triangle").foregroundStyle(Theme.warning)
                    }
                    if p.sessions.isEmpty {
                        Text("Nothing to plan in \(p.window): either nothing is due, or there’s no free study time. Check your study hours in Settings → Scheduling.")
                            .foregroundStyle(.secondary)
                    } else {
                        Card(title: "Proposed · \(p.window)", icon: "calendar.badge.plus") {
                            ForEach(p.sessions) { s in
                                VStack(alignment: .leading, spacing: Space.xxs) {
                                    Text("\(s.when)  \(s.title)")
                                    if let why = s.why { Text(why).font(.captionText).foregroundStyle(.secondary) }
                                }
                                .accessibilityElement(children: .combine)
                            }
                        }
                        Button { Task { await schedule() } } label: {
                            LoadingLabel(title: String(AttributedString(localized: "Add ^[\(p.sessions.count) Session](inflect: true) to Calendar").characters),
                                         loading: working)
                        }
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
        do {
            plan = try await api?.post("/academic/plan", Body(days: days))
            error = nil; retry = nil
        } catch {
            self.error = "Couldn’t make a study plan. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await makePlan() } }
        }
    }

    private func schedule() async {
        guard let id = plan?.planId, let api else { return }
        working = true
        defer { working = false }
        do {
            let r: AcadScheduled = try await api.post("/academic/plan/\(id)/schedule", [String: String]())
            info = String(AttributedString(localized: "Added ^[\(r.addedToCalendar.count) session](inflect: true) to your \(r.calendar).").characters)
            error = nil; retry = nil
            plan = nil
            events.dataChanged()
        } catch {
            self.error = "Couldn’t add the sessions to your calendar. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await schedule() } }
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
    @State private var retry: (() -> Void)?

    var body: some View {
        VStack(spacing: Space.lg) {
            if let d = due {
                if let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                        .frame(maxWidth: 620)
                }
                Text(stats(d.stats)).font(.captionText).foregroundStyle(.secondary)
                if index < d.cards.count {
                    let c = d.cards[index]
                    VStack(alignment: .leading, spacing: Space.md) {
                        Text(c.deck).font(.captionText).foregroundStyle(.secondary)
                        Text(c.front).font(.title3.weight(.medium))
                        if let choices = c.choices {
                            ForEach(Array(choices.enumerated()), id: \.offset) { i, ch in
                                Text("\(Self.letter(i)). \(ch)")
                            }
                        }
                        if revealed {
                            Divider()
                            Text(c.back ?? "").font(.title3)
                            if let s = c.source { Text(s).font(.captionText).foregroundStyle(.secondary) }
                        }
                    }
                    .padding(Space.xl).frame(maxWidth: 620, alignment: .leading)
                    .cardBackground()
                    if revealed {
                        // Neutral buttons: how well you knew it is not a success/warning/danger meaning.
                        HStack(spacing: Space.sm) {
                            gradeButton("Again", 1)
                            gradeButton("Hard", 3)
                            gradeButton("Good", 4)
                            gradeButton("Easy", 5)
                        }
                    } else {
                        Button("Show Answer") { revealed = true }.keyboardShortcut(.space, modifiers: []).primaryAction()
                    }
                } else {
                    EmptyState(icon: "checkmark.seal", title: "No cards due", message: "Make flashcards by asking the assistant, e.g. “make 10 flashcards on chapter 5”.")
                }
            } else if let error {
                EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your flashcards",
                           message: error, actionTitle: "Try Again") { Task { await load() } }
            } else {
                LoadingState(text: "Loading flashcards…")
            }
        }
        .padding(Space.xl)
        .frame(maxWidth: .infinity)
        .task { await load() }
    }

    private static func letter(_ i: Int) -> String {
        i < 26 ? String(UnicodeScalar(UInt8(65 + i))) : "\(i + 1)"
    }

    private func stats(_ s: DeckStats) -> String {
        let cards = String(AttributedString(localized: "^[\(s.cards) card](inflect: true)").characters)
        return "\(cards) · \(s.mastered) well known · \(s.dueNow) due"
            + (s.accuracyLast30Days.map { " · \($0)% right (30 days)" } ?? "")
    }

    private func gradeButton(_ title: String, _ grade: Int) -> some View {
        Button(title) { Task { await review(grade) } }.secondaryAction()
    }

    private func load() async {
        do {
            due = try await api?.get("/academic/flashcards/due"); index = 0; revealed = false
            error = nil; retry = nil
        } catch is CancellationError {
        } catch {
            self.error = due == nil
                ? "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
                : "Couldn’t refresh your flashcards. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func review(_ grade: Int) async {
        guard let d = due, index < d.cards.count, let api else { return }
        struct Body: Encodable { let grade: Int }
        struct R: Decodable { let nextReviewInDays: Double }
        do {
            let _: R = try await api.post("/academic/flashcards/\(d.cards[index].id)/review", Body(grade: grade))
            index += 1
            revealed = false
            error = nil; retry = nil
        } catch {
            self.error = "Couldn’t save your answer for this card. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await review(grade) } }
        }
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
    @State private var calculating = false
    @State private var calcError: String?
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                if data != nil, let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                GradeHistoryCard()
                if let d = data {
                    Card(title: "Projected GPA: " + (d.gpa.thisSemester.projectedGpa.map { String(format: "%.2f", $0) } ?? "—"),
                         icon: "graduationcap") {
                        ForEach(d.gpa.thisSemester.courses, id: \.self) { r in
                            Text("\(r.course): \(r.letter) · \(String(format: "%g", r.credits)) credits").font(.secondaryText)
                        }
                        if let cum = d.gpa.projectedCumulativeGpa { Text("Cumulative (projected): \(String(format: "%.2f", cum))") }
                        if !d.gpa.leftOut.isEmpty {
                            Text("Left out: " + d.gpa.leftOut.joined(separator: "; ")).font(.captionText).foregroundStyle(.secondary)
                        }
                        Text(d.gpa.note).font(.smallText).foregroundStyle(Theme.textMuted)
                    }
                    ForEach(d.courses) { g in
                        Card(title: g.course, icon: "book.closed") {
                            if let c = g.canvasCurrentScore {
                                Text("Canvas: \(String(format: "%g", c.percent))% \(c.grade ?? "")  (official)")
                            }
                            if let p = g.currentPercent {
                                Text("Weighted: \(String(format: "%.1f", p))%" + (g.currentLetter.map { " (\($0))" } ?? ""))
                            } else if let p = g.pointsPercent {
                                Text("Points: \(String(format: "%.1f", p))% — weights unknown").foregroundStyle(.secondary)
                            } else if g.canvasCurrentScore == nil {
                                Text("No grades yet").foregroundStyle(.secondary)
                            }
                            ForEach(g.categories ?? [], id: \.self) { c in
                                HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                                    Text("\(c.category) · \(String(format: "%g", c.weight))%")
                                    if !c.confirmed {
                                        Text("from syllabus, unconfirmed").font(.captionText).foregroundStyle(Theme.warning)
                                    }
                                    Spacer()
                                    Text(c.percent.map { String(format: "%.1f%%", $0) } ?? "—").monospacedDigit()
                                }
                                .font(.secondaryText)
                                .accessibilityElement(children: .combine)
                            }
                            if let w = g.warning { Text(w).font(.captionText).foregroundStyle(Theme.warning) }
                        }
                    }
                    Card(title: "What do I need?", icon: "function") {
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: Space.sm) { calculator(d) }
                            VStack(alignment: .leading, spacing: Space.sm) { calculator(d) }
                        }
                        if let calcError {
                            ErrorBanner(message: calcError, onDismiss: { self.calcError = nil },
                                        onRetry: { Task { await required() } })
                        }
                        if let r = result {
                            if let need = r.needInformation { Text(need).foregroundStyle(Theme.warning) }
                            if let v = r.verdict { Text(v).font(.sectionTitle) }
                            if let f = r.formula { Text(f).font(.captionText).foregroundStyle(.secondary).textSelection(.enabled) }
                            ForEach(r.assumptions ?? [], id: \.self) { Text("• " + $0).font(.captionText) }
                        }
                        Text("Set weights, credits or grades by telling the assistant, e.g. “finance is homework 30%, midterm 30%, final 40%”.")
                            .font(.captionText).foregroundStyle(.secondary)
                    }
                } else if let error {
                    Card {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your grades",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    }
                } else {
                    LoadingState(text: "Loading grades…")
                }
            }
            .padding(Layout.page)
        }
        .task { await load() }
    }

    @ViewBuilder private func calculator(_ d: AcadGrades) -> some View {
        Picker("Course", selection: $courseId) {
            Text("Choose").tag(Int?.none)
            ForEach(d.courses) { Text($0.course).tag(Optional($0.courseId)) }
        }.fixedSize()
        HStack(spacing: Space.sm) {
            TextField("Target grade", text: $target, prompt: Text("A")).frame(width: 60)
            Text("on")
            TextField("Graded item", text: $item, prompt: Text("Final")).frame(width: 100)
            Button { Task { await required() } } label: { LoadingLabel(title: "Calculate", loading: calculating) }
                .disabled(courseId == nil || calculating)
        }
    }

    private func load() async {
        do {
            data = try await api?.get("/academic/grades")
            error = nil; retry = nil
        } catch is CancellationError {
        } catch {
            self.error = data == nil
                ? "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
                : "Couldn’t refresh your grades. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func required() async {
        guard let cid = courseId else { return }
        struct Body: Encodable { let courseId: Int; let target: String; let item: String }
        calculating = true
        defer { calculating = false }
        do {
            result = try await api?.post("/academic/grades/required", Body(courseId: cid, target: target, item: item))
            calcError = nil
        } catch {
            calcError = "Couldn’t work out the grade you need. Check the target and item, then try again. (\(error.localizedDescription))"
        }
    }
}
