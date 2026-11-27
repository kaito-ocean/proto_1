import SwiftUI

struct SchoolView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openNote: (Int) -> Void

    @State private var courses: [Course] = []
    @State private var selected: Int?
    @State private var showArchived = false
    @State private var creating = false
    @State private var error: String?

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                List(selection: $selected) {
                    Section("Courses") {
                        ForEach(courses.filter { !$0.archived }) { row($0) }
                    }
                    if showArchived && courses.contains(where: \.archived) {
                        Section("Archived") { ForEach(courses.filter(\.archived)) { row($0) } }
                    }
                }
                .listStyle(.sidebar).themedScroll()
                Divider()
                HStack {
                    Button { creating = true } label: { Label("New Course", systemImage: "plus") }.buttonStyle(.borderless)
                    Spacer()
                    Toggle("Archived", isOn: $showArchived).toggleStyle(.checkbox).font(.caption)
                }
                .padding(8)
            }
            .frame(minWidth: 200, idealWidth: 230, maxWidth: 300)

            Group {
                if let id = selected, let course = courses.first(where: { $0.id == id }) {
                    CourseDetailView(course: course, openNote: openNote)
                } else if courses.isEmpty {
                    ContentUnavailableView {
                        Label("No courses yet", systemImage: "graduationcap")
                    } description: {
                        Text("Add your courses with their weekly class times. Classes then appear in My Schedule automatically.")
                    } actions: {
                        Button("Add Course") { creating = true }
                    }
                } else {
                    UpcomingWorkView()
                }
            }
            .frame(minWidth: 480, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("School")
        .task(id: "\(showArchived)|\(events.dataVersion)") { await load() }
        .sheet(isPresented: $creating) { CourseEditor(course: nil) { events.dataChanged() } }
        .overlay(alignment: .bottom) {
            if let error { ErrorBanner(message: error) { self.error = nil }.padding() }
        }
    }

    private func row(_ c: Course) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(c.name)
                if c.canvasCourseId != nil { CanvasBadge() }
            }
            if let p = c.professor, !p.isEmpty { Text(p).font(.caption).foregroundStyle(.secondary) }
        }
        .tag(c.id)
    }

    private func load() async {
        guard let api else { return }
        do {
            courses = try await api.get("/courses", query: ["include_archived": showArchived ? "true" : "false"])
            if let s = selected, !courses.contains(where: { $0.id == s }) { selected = nil }
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }
}

/// Shown when no course is selected: everything due across all courses.
private struct UpcomingWorkView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var items: [Assignment] = []

    var body: some View {
        List {
            Section("All upcoming assignments & exams") {
                if items.isEmpty { Text("Nothing due. Select a course to add assignments.").foregroundStyle(.secondary) }
                ForEach(items) { AssignmentRow(assignment: $0, showCourse: true) }
            }
        }
        .listStyle(.inset).themedScroll()
        .task(id: events.dataVersion) {
            items = (try? await api?.get("/assignments", query: ["completed": "false"])) ?? []
        }
    }
}

struct CourseDetailView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let course: Course
    var openNote: (Int) -> Void

    @State private var assignments: [Assignment] = []
    @State private var notes: [NoteSummary] = []
    @State private var showDone = false
    @State private var editingCourse = false
    @State private var newAssignmentKind: String?
    @State private var editingAssignment: Assignment?
    @State private var error: String?

    var body: some View {
        List {
            Section {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text(course.name).font(.title2.weight(.semibold))
                        Spacer()
                        Button("Edit Course") { editingCourse = true }
                    }
                    Text([course.professor, course.semester].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                        .foregroundStyle(.secondary)
                    if let d = course.description, !d.isEmpty { Text(d).font(.callout) }
                    if let meetings = course.schedule, !meetings.isEmpty {
                        HStack { ForEach(meetings) { Text($0.label).font(.caption).padding(4).background(.quaternary, in: Capsule()) } }
                    }
                }
                .padding(.vertical, 4)
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }

            Section {
                ForEach(assignments.filter { showDone || !$0.completed }) { a in
                    AssignmentRow(assignment: a, showCourse: false)
                        .contentShape(Rectangle())
                        .onTapGesture(count: 2) { editingAssignment = a }
                        .contextMenu {
                            Button("Edit…") { editingAssignment = a }
                            Button("Delete", role: .destructive) { Task { await deleteAssignment(a) } }
                        }
                }
                if assignments.isEmpty { Text("No assignments or exams yet.").foregroundStyle(.secondary) }
            } header: {
                HStack {
                    Text("Assignments & exams")
                    Spacer()
                    Toggle("Show completed", isOn: $showDone).toggleStyle(.checkbox).font(.caption)
                    Menu("Add") {
                        Button("Assignment") { newAssignmentKind = "assignment" }
                        Button("Exam") { newAssignmentKind = "exam" }
                        Button("Quiz") { newAssignmentKind = "quiz" }
                        Button("Project") { newAssignmentKind = "project" }
                    }
                    .fixedSize()
                }
            }

            Section("Notes") {
                ForEach(notes) { n in
                    Button { openNote(n.id) } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(n.title)
                            Text(n.preview).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }
                    .buttonStyle(.plain)
                }
                if notes.isEmpty { Text("No notes for this course yet. Create them in Notes.").foregroundStyle(.secondary) }
            }
        }
        .listStyle(.inset).themedScroll()
        .task(id: "\(course.id)|\(events.dataVersion)") { await load() }
        .sheet(isPresented: $editingCourse) { CourseEditor(course: course) { events.dataChanged() } }
        .sheet(item: Binding(get: { newAssignmentKind.map { IdentifiedString(value: $0) } }, set: { newAssignmentKind = $0?.value })) {
            AssignmentEditor(assignment: nil, courseId: course.id, kind: $0.value) { events.dataChanged() }
        }
        .sheet(item: $editingAssignment) { a in
            AssignmentEditor(assignment: a, courseId: course.id, kind: a.kind) { events.dataChanged() }
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            async let a: [Assignment] = api.get("/assignments", query: ["course_id": "\(course.id)"])
            async let n: [NoteSummary] = api.get("/notes", query: ["course_id": "\(course.id)"])
            (assignments, notes) = try await (a, n)
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }

    private func deleteAssignment(_ a: Assignment) async {
        do { try await api?.delete("/assignments/\(a.id)"); events.dataChanged() } catch { self.error = error.localizedDescription }
    }
}

struct IdentifiedString: Identifiable { let value: String; var id: String { value } }

struct AssignmentRow: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let assignment: Assignment
    var showCourse: Bool

    var body: some View {
        HStack(spacing: 10) {
            Button {
                Task {
                    let _: Assignment? = try? await api?.patch("/assignments/\(assignment.id)", ["completed": !assignment.completed])
                    events.dataChanged()
                }
            } label: {
                Image(systemName: assignment.completed ? "checkmark.circle.fill" : "circle")
                    .font(.title3).foregroundStyle(assignment.completed ? Color.green : .secondary)
            }
            .buttonStyle(.plain)
            Image(systemName: icon).foregroundStyle(assignment.kind == "exam" ? .red : .secondary)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(assignment.title).strikethrough(assignment.completed)
                    if assignment.canvasAssignmentId != nil { CanvasBadge() }
                }
                HStack(spacing: 8) {
                    if showCourse, let c = assignment.courseName { Text(c) }
                    if let due = assignment.dueAt {
                        Text(due.relativeDue).foregroundStyle(assignment.isOverdue ? .red : .secondary)
                    } else {
                        Text("No due date")
                    }
                }
                .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if assignment.canvasAssignmentId != nil, let link = assignment.materials?.first, let url = URL(string: link) {
                Link(destination: url) { Image(systemName: "arrow.up.right.square") }
                    .help("Open in Canvas")
            }
            PriorityBadge(priority: assignment.priority)
        }
        .padding(.vertical, 2)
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
                TextField("Semester", text: Binding($input.semester, default: ""), prompt: Text("e.g. Fall 2026"))
                TextField("Description", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical).lineLimit(2...5)
                if course != nil { Toggle("Archived (hide from lists and schedule)", isOn: $input.archived) }
            }
            Section("Weekly class times") {
                ForEach($input.schedule.indices, id: \.self) { i in
                    MeetingRow(meeting: $input.schedule[i]) { input.schedule.remove(at: i) }
                }
                Button("Add class time") {
                    input.schedule.append(CourseMeeting(weekday: 0, start: "09:00", end: "10:15", location: nil))
                }
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 520, height: 520)
        .sheetTitle(course == nil ? "New Course" : "Edit Course")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if course != nil {
                ToolbarItem(placement: .destructiveAction) { Button("Delete Course…", role: .destructive) { confirmDelete = true } }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(course == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .confirmationDialog("Delete \(course?.name ?? "course")?", isPresented: $confirmDelete) {
            Button("Delete course and its assignments", role: .destructive) { Task { await delete() } }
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
        } catch { self.error = error.localizedDescription }
    }

    private func delete() async {
        guard let course else { return }
        do { try await api?.delete("/courses/\(course.id)"); onSaved(); dismiss() } catch { self.error = error.localizedDescription }
    }
}

private struct MeetingRow: View {
    @Binding var meeting: CourseMeeting
    var onRemove: () -> Void

    var body: some View {
        HStack {
            Picker("", selection: $meeting.weekday) {
                ForEach(0..<7, id: \.self) { Text(CourseMeeting.weekdayNames[$0]).tag($0) }
            }
            .labelsHidden().frame(width: 120)
            DatePicker("", selection: timeBinding(\.start), displayedComponents: .hourAndMinute).labelsHidden()
            Text("–")
            DatePicker("", selection: timeBinding(\.end), displayedComponents: .hourAndMinute).labelsHidden()
            TextField("Room", text: Binding($meeting.location, default: ""), prompt: Text("Room"))
                .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 90)
            Button(role: .destructive, action: onRemove) { Image(systemName: "minus.circle") }.buttonStyle(.borderless)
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
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 460)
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
        } catch { self.error = error.localizedDescription }
    }
}

/// Marks School items copied from Canvas. Canvas keeps them up to date; your own edits are kept until Canvas
/// changes that field.
struct CanvasBadge: View {
    var body: some View {
        Text("Canvas")
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 5).padding(.vertical, 1)
            .background(Color.red.opacity(0.15), in: Capsule())
            .foregroundStyle(.red)
            .help("Copied from Canvas and kept up to date. Your edits here stay until Canvas changes that field. Nothing is ever changed in Canvas.")
    }
}
