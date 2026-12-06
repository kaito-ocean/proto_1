import SwiftUI

/// Academics → Classes: classes grouped by term, and one page per class with everything about it.
struct ClassesTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openNote: (Int) -> Void

    @State private var courses: [Course] = []
    @State private var selected: Int?
    @State private var term: String?   // Term.label; nil = all terms
    @State private var showArchived = false
    @State private var creating = false
    @State private var loaded = false
    @State private var error: String?
    @State private var didPickTerm = false

    private var terms: [Term] {
        Array(Set(courses.map { Term($0.semester) })).sorted(by: >)
    }

    private var visible: [Course] {
        courses.filter { (showArchived || !$0.archived) && (term == nil || Term($0.semester).label == term) }
    }

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                HStack(spacing: Space.sm) {
                    Picker("Term", selection: $term) {
                        Text("All terms").tag(String?.none)
                        ForEach(terms, id: \.self) { Text($0.label).tag(Optional($0.label)) }
                    }
                    .labelsHidden()
                    IconButton(icon: "plus", help: "New class") { creating = true }
                }
                .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
                List {
                    if loaded && visible.isEmpty {
                        Text(courses.isEmpty ? "No classes yet." : "No classes in this term.").foregroundStyle(.secondary)
                    }
                    let active = visible.filter { !$0.archived }
                    if !active.isEmpty { Section(term ?? "Classes") { ForEach(active) { row($0) } } }
                    let archived = visible.filter(\.archived)
                    if !archived.isEmpty { Section("Archived") { ForEach(archived) { row($0) } } }
                }
                .listStyle(.sidebar).themedScroll()
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    // Same height and line as the Settings bar in the main sidebar, so the lines line up.
                    VStack(spacing: 0) {
                        ThemeLine()
                        Toggle("Show archived classes", isOn: $showArchived).toggleStyle(.trailingSwitch).controlSize(.small)
                            .padding(.horizontal, Space.lg)
                            .frame(maxWidth: .infinity, minHeight: BottomBar.height - 1, maxHeight: BottomBar.height - 1,
                                   alignment: .leading)
                    }
                    .background(Theme.background)
                }
            }
            .frame(minWidth: 210, idealWidth: 240, maxWidth: 320)

            Group {
                if let id = selected, let course = courses.first(where: { $0.id == id }) {
                    ClassPage(course: course, openNote: openNote)
                } else if !loaded {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your classes",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                            .frame(maxHeight: .infinity)
                    } else {
                        LoadingState(text: "Loading classes…").frame(maxHeight: .infinity)
                    }
                } else if courses.isEmpty {
                    EmptyState(icon: "graduationcap", title: "No classes yet",
                               message: "Add your classes with their weekly times (or connect Canvas in Settings). Class times then appear in your calendar.",
                               actionTitle: "Add Class") { creating = true }
                        .frame(maxHeight: .infinity)
                } else {
                    EmptyState(icon: "sidebar.left", title: "Choose a class",
                               message: "Each class page has its assignments, syllabus and materials, lectures, notes and grades.")
                        .frame(maxHeight: .infinity)
                }
            }
            .frame(minWidth: 520, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: "\(showArchived)|\(events.dataVersion)") { await load() }
        .onChange(of: term) { if let s = selected, !visible.contains(where: { $0.id == s }) { selected = visible.first?.id } }
        .sheet(isPresented: $creating) { CourseEditor(course: nil) { events.dataChanged() } }
        .overlay(alignment: .bottom) {
            if loaded, let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    .padding(Space.lg)
            }
        }
    }

    private func row(_ c: Course) -> some View {
        HStack(spacing: Space.sm) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(GradesChart.shortName(c.name)).lineLimit(1)
                Text([c.professor, term == nil ? Term(c.semester).label : nil].compactMap { $0 }.filter { !$0.isEmpty && $0 != "No term" }
                    .joined(separator: " · "))
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: Space.sm)
            if c.canvasCourseId != nil { CanvasBadge() }  // right-aligned, so every badge lines up
        }
        .help(c.name)
        .selectableRow(selected == c.id) { selected = c.id }
    }

    private func load() async {
        guard let api else { return }
        do {
            courses = try await api.get("/courses", query: ["include_archived": "true"])
            if !didPickTerm {  // start on the current term when there are classes in it, else the newest term
                didPickTerm = true
                let current = Term.current.label
                term = terms.contains { $0.label == current } ? current : terms.first { $0.raw != "" }?.label
            }
            if let s = selected, !visible.contains(where: { $0.id == s }) { selected = nil }
            if selected == nil { selected = visible.first { !$0.archived }?.id }  // open the first class right away
            loaded = true
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your classes. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }
}

/// Academics → Assignments: everything due, across classes.
struct AllAssignmentsTab: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var items: [Assignment] = []
    @State private var courses: [Course] = []
    @State private var filter: Int?
    @State private var showDone = false
    @State private var editing: Assignment?
    @State private var loaded = false
    @State private var error: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.md) {
                HStack {
                    CoursePicker(courses: courses.filter { !$0.archived }, selection: $filter, noneLabel: "All classes")
                    Spacer()
                    Toggle("Show completed", isOn: $showDone).toggleStyle(.switch).controlSize(.small)
                }
                let shown = items.filter { filter == nil || $0.courseId == filter }
                    .sorted { ($0.dueAt ?? .distantFuture) < ($1.dueAt ?? .distantFuture) }
                if !loaded {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your assignments",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    } else {
                        LoadingState(text: "Loading assignments…")
                    }
                } else {
                    if let error {
                        ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
                    }
                    if shown.isEmpty {
                        EmptyState(icon: "checkmark.circle", title: showDone ? "No assignments" : "Nothing due",
                                   message: "Add assignments and exams on a class page, or sync them from Canvas.")
                    } else {
                        VStack(spacing: 0) {
                            ForEach(shown) { a in
                                AssignmentRow(assignment: a, showCourse: true) { self.error = $0 }
                                    .padding(.vertical, Space.xs)
                                    .contentShape(Rectangle())
                                    .onTapGesture(count: 2) { editing = a }
                                    .contextMenu { Button("Edit…") { editing = a } }
                                    .accessibilityAction(named: "Edit") { editing = a }
                                if a.id != shown.last?.id { Divider() }
                            }
                        }
                    }
                }
            }
            .padding(Layout.page)
        }
        .task(id: "\(showDone)|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { a in AssignmentEditor(assignment: a, courseId: a.courseId, kind: a.kind) { events.dataChanged() } }
    }

    private func load() async {
        guard let api else { return }
        courses = (try? await api.get("/courses")) ?? []
        do {
            items = try await api.get("/assignments", query: ["completed": showDone ? nil : "false"])
            loaded = true
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh your assignments. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }
}

/// Everything about one class.
struct ClassPage: View {
    enum Section: String, CaseIterable, Identifiable {
        case assignments = "Assignments", materials = "Syllabus & Materials", lectures = "Lectures", notes = "Notes", grades = "Grades"
        var id: String { rawValue }
    }

    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let course: Course
    var openNote: (Int) -> Void

    @State private var section: Section = .assignments
    @State private var assignments: [Assignment] = []
    @State private var loaded = false
    @State private var showDone = false
    @State private var editingCourse = false
    @State private var newAssignmentKind: String?
    @State private var editingAssignment: Assignment?
    @State private var deletingAssignment: Assignment?
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.lg) {
                header
                Picker("Class section", selection: $section) { ForEach(Section.allCases) { Text($0.rawValue).tag($0) } }
                    .pickerStyle(.segmented).labelsHidden()
                if let error, loaded || section != .assignments {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                switch section {
                case .assignments: assignmentsSection
                case .materials: MaterialsList(courseId: course.id)
                case .lectures: LecturesList(courseId: course.id, openNote: openNote)
                case .notes: ClassNotesList(course: course, openNote: openNote)
                case .grades: GradeHistoryCard(courseId: course.id)
                }
            }
            .padding(Layout.page)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task(id: "\(course.id)|\(events.dataVersion)") { await load() }
        .sheet(isPresented: $editingCourse) { CourseEditor(course: course) { events.dataChanged() } }
        .sheet(item: Binding(get: { newAssignmentKind.map { IdentifiedString(value: $0) } }, set: { newAssignmentKind = $0?.value })) {
            AssignmentEditor(assignment: nil, courseId: course.id, kind: $0.value) { events.dataChanged() }
        }
        .sheet(item: $editingAssignment) { a in
            AssignmentEditor(assignment: a, courseId: course.id, kind: a.kind) { events.dataChanged() }
        }
        .confirmDelete($deletingAssignment, title: { "Delete “\($0.title)”?" }) { a in Task { await deleteAssignment(a) } }
    }

    private var header: some View {
        let open = assignments.filter { !$0.completed }
        let next = open.compactMap(\.dueAt).filter { $0 > .now }.min()
        let overdue = open.filter(\.isOverdue).count
        return VStack(alignment: .leading, spacing: Space.md) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: Space.xs) {
                    HStack(spacing: Space.sm) {
                        Text(course.name).font(.pageTitle)
                        if course.canvasCourseId != nil { CanvasBadge() }
                    }
                    .accessibilityAddTraits(.isHeader)
                    Text([course.professor, Term(course.semester).raw.isEmpty ? nil : Term(course.semester).label]
                        .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                        .foregroundStyle(.secondary)
                    if let d = course.description, !d.isEmpty {
                        Text(d).font(.secondaryText).foregroundStyle(.secondary).lineLimit(3).help(d)
                    }
                }
                Spacer()
                Button { editingCourse = true } label: { Label("Edit Class", systemImage: "pencil") }
            }
            if loaded {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.xxl) { stats(open: open.count, overdue: overdue, next: next) }
                    HStack(spacing: Space.xl) { stats(open: open.count, overdue: overdue, next: next) }
                    VStack(alignment: .leading, spacing: Space.sm) { stats(open: open.count, overdue: overdue, next: next) }
                }
            }
            if let meetings = course.schedule, !meetings.isEmpty {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.sm) { meetingChips(meetings) }
                    VStack(alignment: .leading, spacing: Space.xs) { meetingChips(meetings) }
                }
            }
        }
        .padding(Layout.cardPadding)
        .cardBackground()
    }

    @ViewBuilder private func stats(open: Int, overdue: Int, next: Date?) -> some View {
        stat("\(open)", "open")
        stat("\(assignments.count - open)", "completed")
        stat("\(overdue)", "overdue", color: overdue > 0 ? Theme.danger : Theme.textPrimary)
        stat(next.map { $0.relativeDue } ?? "—", "next due")
    }

    @ViewBuilder private func meetingChips(_ meetings: [CourseMeeting]) -> some View {
        ForEach(meetings) {
            Label($0.label, systemImage: "clock").font(.captionText)
                .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
                .background(Theme.surfaceSecondary, in: Capsule())
                .accessibilityLabel("Class time: \($0.label)")
        }
    }

    private func stat(_ value: String, _ label: String, color: Color = Theme.textPrimary) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(value).font(.metricSmall).foregroundStyle(color).lineLimit(1)
            Text(label).font(.captionText).foregroundStyle(.secondary)
        }
        .fixedSize()
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder private var assignmentsSection: some View {
        HStack {
            Spacer()
            Toggle("Show completed", isOn: $showDone).toggleStyle(.switch).controlSize(.small)
            Menu {
                Button("Assignment") { newAssignmentKind = "assignment" }
                Button("Exam") { newAssignmentKind = "exam" }
                Button("Quiz") { newAssignmentKind = "quiz" }
                Button("Project") { newAssignmentKind = "project" }
            } label: { Label("Add", systemImage: "plus") }
            .fixedSize()
        }
        let shown = assignments.filter { showDone || !$0.completed }
        if !loaded {
            if let error {
                EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load this class’s assignments",
                           message: error, actionTitle: "Try Again") { Task { await load() } }
            } else {
                LoadingState(text: "Loading assignments…")
            }
        } else if shown.isEmpty {
            if assignments.isEmpty {
                EmptyState(icon: "checklist", title: "No assignments or exams yet",
                           message: "Add them with Add, or sync them from Canvas in Settings → Academics & Canvas.")
            } else {
                let done = assignments.filter(\.completed).count
                EmptyState(icon: "checkmark.seal", title: "Nothing open — you’re all caught up",
                           message: String(AttributedString(localized: "^[\(done) completed assignment](inflect: true) in this class.").characters),
                           actionTitle: "Show Completed") { showDone = true }
            }
        } else {
            VStack(spacing: 0) {
                ForEach(shown) { a in
                    AssignmentRow(assignment: a, showCourse: false) { self.error = $0; retry = nil }
                        .padding(.vertical, Space.xs)
                        .contentShape(Rectangle())
                        .onTapGesture(count: 2) { editingAssignment = a }
                        .contextMenu {
                            Button("Edit…") { editingAssignment = a }
                            Button("Delete…", role: .destructive) { deletingAssignment = a }
                        }
                        .accessibilityAction(named: "Edit") { editingAssignment = a }
                        .accessibilityAction(named: "Delete") { deletingAssignment = a }
                    if a.id != shown.last?.id { Divider() }
                }
            }
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            assignments = try await api.get("/assignments", query: ["course_id": "\(course.id)"])
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh this class’s assignments. Try again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func deleteAssignment(_ a: Assignment) async {
        do {
            try await api?.delete("/assignments/\(a.id)")
            events.dataChanged()
        } catch {
            self.error = "Couldn’t delete “\(a.title)”. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await deleteAssignment(a) } }
        }
    }
}

struct IdentifiedString: Identifiable { let value: String; var id: String { value } }

struct AssignmentRow: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let assignment: Assignment
    var showCourse: Bool
    /// Shows why marking it done (or not done) failed.
    var onError: (String) -> Void = { _ in }

    var body: some View {
        HStack(spacing: Space.md) {
            Button {
                Task {
                    do {
                        let _: Assignment? = try await api?.patch("/assignments/\(assignment.id)", ["completed": !assignment.completed])
                        events.dataChanged()
                    } catch {
                        onError("Couldn’t mark “\(assignment.title)” \(assignment.completed ? "not done" : "done"). Try again in a moment. (\(error.localizedDescription))")
                    }
                }
            } label: {
                Image(systemName: assignment.completed ? "checkmark.circle.fill" : "circle")
                    .font(.title3).foregroundStyle(assignment.completed ? Theme.success : .secondary)
            }
            .buttonStyle(.press)
            .help(assignment.completed ? "Mark not done" : "Mark done")
            .accessibilityLabel(assignment.completed ? "Mark “\(assignment.title)” not done" : "Mark “\(assignment.title)” done")
            Image(systemName: icon).foregroundStyle(.secondary)
                .accessibilityLabel(assignment.kind.capitalized)
            VStack(alignment: .leading, spacing: Space.xxs) {
                HStack(spacing: Space.sm) {
                    Text(assignment.title).strikethrough(assignment.completed)
                        .accessibilityValue(assignment.completed ? "done" : "")
                    if assignment.canvasAssignmentId != nil { CanvasBadge() }
                }
                HStack(spacing: Space.sm) {
                    if showCourse, let c = assignment.courseName { Text(c) }
                    if let due = assignment.dueAt {
                        // Overdue is said in words too, not only in red.
                        Text(assignment.isOverdue ? "Overdue · \(due.relativeDue)" : due.relativeDue)
                            .foregroundStyle(assignment.isOverdue ? Theme.danger : Theme.textSecondary)
                    } else {
                        Text("No due date")
                    }
                }
                .font(.captionText).foregroundStyle(.secondary)
            }
            Spacer()
            if assignment.canvasAssignmentId != nil, let link = assignment.materials?.first, let url = URL(string: link) {
                Link(destination: url) { Image(systemName: "arrow.up.right.square") }
                    .help("Open in Canvas")
                    .accessibilityLabel("Open “\(assignment.title)” in Canvas")
            }
            PriorityBadge(priority: assignment.priority)
        }
        .padding(.vertical, Space.xxs)
    }

    private var icon: String {
        switch assignment.kind {
        case "exam": "doc.text.magnifyingglass"
        case "quiz": "questionmark.circle"
        case "project": "folder"
        default: "doc.text"
        }
    }
}

struct CourseEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let course: Course?
    var onSaved: () -> Void

    @State private var input = CourseInput(name: "")
    @State private var confirmDelete = false
    @State private var error: String?

    var body: some View {
        Form {
            Section {
                TextField("Name", text: $input.name, prompt: Text("e.g. Accounting 101"))
                TextField("Professor", text: Binding($input.professor, default: ""), prompt: Text("Optional"))
                TermField(value: $input.semester)
                TextField("Description", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical).lineLimit(2...5)
                if course != nil { Toggle("Archived (hide from lists and schedule)", isOn: $input.archived) }
            }
            Section("Weekly class times") {
                ForEach($input.schedule.indices, id: \.self) { i in
                    MeetingRow(meeting: $input.schedule[i]) { input.schedule.remove(at: i) }
                }
                Button("Add Class Time") {
                    input.schedule.append(CourseMeeting(weekday: 0, start: "09:00", end: "10:15", location: nil))
                }
            }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide).frame(minHeight: 520)
        .sheetTitle(course == nil ? "New Class" : "Edit Class")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if course != nil {
                ToolbarItem(placement: .destructiveAction) { Button("Delete Class…", role: .destructive) { confirmDelete = true } }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(course == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .confirmationDialog("Delete “\(course?.name ?? "this class")”?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete Class and Assignments", role: .destructive) { Task { await delete() } }
        } message: {
            Text("Its assignments and exams are deleted. Your notes are kept but unlinked from the course. Archiving instead keeps everything.")
        }
        .onAppear {
            if let c = course {
                input = CourseInput(name: c.name, professor: c.professor, description: c.description, semester: c.semester,
                                    schedule: c.schedule ?? [], archived: c.archived)
            }
        }
    }

    private func save() async {
        guard let api else { return }
        do {
            if let course {
                let _: Course = try await api.patch("/courses/\(course.id)", input)
            } else {
                let _: Course = try await api.post("/courses", input)
            }
            onSaved(); dismiss()
        } catch {
            self.error = "Couldn’t save this class. Your changes are still here; try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func delete() async {
        guard let course else { return }
        do {
            try await api?.delete("/courses/\(course.id)"); onSaved(); dismiss()
        } catch {
            self.error = "Couldn’t delete “\(course.name)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

private struct MeetingRow: View {
    @Binding var meeting: CourseMeeting
    var onRemove: () -> Void

    var body: some View {
        HStack {
            Picker("Day", selection: $meeting.weekday) {
                ForEach(0..<7, id: \.self) { Text(CourseMeeting.weekdayNames[$0]).tag($0) }
            }
            .labelsHidden().frame(width: 120)
            DatePicker("Starts", selection: timeBinding(\.start), displayedComponents: .hourAndMinute).labelsHidden()
            Text("–").accessibilityHidden(true)
            DatePicker("Ends", selection: timeBinding(\.end), displayedComponents: .hourAndMinute).labelsHidden()
            TextField("Room", text: Binding($meeting.location, default: ""), prompt: Text("Room"))
                .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 90)
            IconButton(icon: "minus.circle", help: "Remove class time", role: .destructive, action: onRemove)
        }
    }

    /// Edits an "HH:MM" string with a native time picker.
    private func timeBinding(_ kp: WritableKeyPath<CourseMeeting, String>) -> Binding<Date> {
        Binding(
            get: {
                let p = meeting[keyPath: kp].split(separator: ":").compactMap { Int($0) }
                return AppTime.calendar.date(bySettingHour: p.first ?? 9, minute: p.last ?? 0, second: 0, of: .now)!
            },
            set: {
                let c = AppTime.calendar.dateComponents([.hour, .minute], from: $0)
                meeting[keyPath: kp] = String(format: "%02d:%02d", c.hour!, c.minute!)
            })
    }
}

struct AssignmentEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let assignment: Assignment?
    let courseId: Int
    let kind: String
    var onSaved: () -> Void

    @State private var input = AssignmentInput(courseId: 0, title: "")
    @State private var hasDue = true
    @State private var due = AppTime.calendar.date(bySettingHour: 23, minute: 59, second: 0, of: .now.addingTimeInterval(7 * 86400))!
    @State private var materials = ""
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Title", text: $input.title, prompt: Text("e.g. Problem set 4"))
            Picker("Type", selection: $input.kind) {
                ForEach(["assignment", "exam", "quiz", "project"], id: \.self) { Text($0.capitalized).tag($0) }
            }
            Toggle("Due date", isOn: $hasDue)
            if hasDue { DatePicker("Due", selection: $due) }
            Picker("Priority", selection: $input.priority) { ForEach(Priority.allCases) { Text($0.label).tag($0) } }
            TextField("Description", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical).lineLimit(2...6)
            TextField("Materials", text: $materials, prompt: Text("Links or file paths, one per line"), axis: .vertical).lineLimit(2...5)
            if assignment != nil { Toggle("Completed", isOn: $input.completed) }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(assignment == nil ? "New \(kind.capitalized)" : "Edit \(assignment!.kind.capitalized)")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button(assignment == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .onAppear {
            input.courseId = courseId
            input.kind = kind
            if let a = assignment {
                input = AssignmentInput(courseId: a.courseId, title: a.title, description: a.description, kind: a.kind,
                                        dueAt: a.dueAt, priority: a.priority, completed: a.completed, materials: a.materials ?? [])
                hasDue = a.dueAt != nil
                if let d = a.dueAt { due = d }
                materials = (a.materials ?? []).joined(separator: "\n")
            }
        }
    }

    private func save() async {
        guard let api else { return }
        var body = input
        body.dueAt = hasDue ? due : nil
        body.materials = materials.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        if body.description?.isEmpty == true { body.description = nil }
        do {
            if let assignment {
                let _: Assignment = try await api.patch("/assignments/\(assignment.id)", body)
            } else {
                let _: Assignment = try await api.post("/assignments", body)
            }
            onSaved(); dismiss()
        } catch {
            self.error = "Couldn’t save “\(body.title)”. Your changes are still here; try again in a moment. (\(error.localizedDescription))"
        }
    }
}

/// Marks School items copied from Canvas. Canvas keeps them up to date; your own edits are kept until Canvas
/// changes that field.
struct CanvasBadge: View {
    @Environment(\.backgroundProminence) private var prominence  // .increased on a selected list row

    var body: some View {
        let selected = prominence == .increased
        Text("Canvas")
            .font(.badge)
            .padding(.horizontal, Space.xs).padding(.vertical, Space.xxs)
            // A source label, not a warning: neutral, not red.
            .background(selected ? Theme.onAccent.opacity(0.2) : Theme.surfaceSecondary, in: Capsule())
            .foregroundStyle(selected ? Theme.onAccent : Theme.textSecondary)
            .help("Copied from Canvas and kept up to date. Your edits here stay until Canvas changes that field. Nothing is ever changed in Canvas.")
            .accessibilityLabel("From Canvas")
    }
}


/// Term picker for a class: season + year, stored as e.g. "Fall 2026" (keeps any other text Canvas gave it).
struct TermField: View {
    @Binding var value: String?

    var body: some View {
        let t = Term(value)
        LabeledContent("Term") {
            HStack {
                Picker("Season", selection: Binding(
                    get: { t.season ?? (t.raw.isEmpty ? "" : "custom") },
                    set: { s in value = s.isEmpty ? nil : s == "custom" ? t.raw : Term(season: s, year: t.year ?? currentYear).raw })) {
                    Text("None").tag("")
                    ForEach(Term.seasons, id: \.self) { Text($0).tag($0) }
                    if t.season == nil && !t.raw.isEmpty { Text(t.raw).tag("custom") }
                }
                .labelsHidden().fixedSize()
                if t.season != nil {
                    Stepper(value: Binding(get: { t.year ?? currentYear },
                                           set: { value = Term(season: t.season, year: $0).raw }), in: 2000...2100) {
                        Text(String(t.year ?? currentYear)).monospacedDigit()
                    }
                    .fixedSize()
                    .accessibilityLabel("Year")
                    .accessibilityValue(String(t.year ?? currentYear))
                }
            }
        }
    }

    private var currentYear: Int { AppTime.calendar.component(.year, from: .now) }
}
