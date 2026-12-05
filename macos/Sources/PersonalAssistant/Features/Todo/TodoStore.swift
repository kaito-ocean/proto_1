import SwiftUI

/// State and actions for the To-Do List. Every change goes to the backend (the same task records the chat uses),
/// then the lists reload, so the view always shows what is saved.
@MainActor @Observable
final class TodoStore {
    var api: APIClient?
    var onChange: () -> Void = {}

    var place: TodoPlace = .today
    var tasks: [TaskItem] = []
    var projects: [TodoProject] = []
    var overview: TaskOverview?
    var stats: TaskStats?
    var selectedId: Int?
    var loading = false
    var loaded = false
    /// The last load failed and nothing has loaded yet: the list shows an error, not an empty state.
    var loadFailed = false
    var error: String?
    /// The failed action, for "Try Again" on the error banner; nil when it can't simply be repeated. Gets the store
    /// passed in, so it never holds on to it.
    private var retryAction: ((TodoStore) -> Void)?
    var retry: (() -> Void)? { retryAction.map { action in { [weak self] in if let self { action(self) } } } }
    var toast: UndoToastData?
    /// Rows that were just ticked: they stay visible (struck through) for a moment before leaving the list.
    var justCompleted: Set<Int> = []

    // search, filters, sort
    var search = ""
    var priorityFilter: Priority?
    var dueFilter: DueFilter?
    var statusFilter: StatusFilter?
    var sort: TodoSort = .smart

    var selected: TaskItem? { tasks.first { $0.id == selectedId } ?? detached }
    /// The task shown in the details panel when it has left the current list (e.g. just completed).
    var detached: TaskItem?

    var hasFilters: Bool { priorityFilter != nil || dueFilter != nil || statusFilter != nil }
    func clearFilters() { priorityFilter = nil; dueFilter = nil; statusFilter = nil }

    func project(_ id: Int?) -> TodoProject? { id.flatMap { pid in projects.first { $0.id == pid } } }

    var title: String {
        if let pid = place.projectId { return project(pid)?.name ?? "Project" }
        return place.title
    }

    func count(_ p: TodoPlace) -> Int? {
        if let pid = p.projectId { return project(pid)?.openCount }
        return overview?.counts[p.countKey]
    }

    /// The current list after the client-side filters (search, project and view are applied by the backend).
    var visible: [TaskItem] {
        let cal = AppTime.calendar
        let startToday = cal.startOfDay(for: .now)
        let endToday = cal.date(byAdding: .day, value: 1, to: startToday)!
        let week = cal.date(byAdding: .day, value: 7, to: startToday)!
        return tasks.filter { t in
            if let p = priorityFilter, t.priority != p { return false }
            if let s = statusFilter, t.status != s.status { return false }
            switch dueFilter {
            case .overdue: return t.isOverdue
            case .today: return t.dueAt.map { $0 >= startToday && $0 < endToday } ?? false
            case .week: return t.isDue(before: week)
            case .noDate: return t.dueAt == nil
            case nil: return true
            }
        }
    }

    // MARK: Loading

    func load() async {
        guard let api else { return }
        if !search.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
        if Task.isCancelled { return }
        loading = true
        defer { loading = false; loaded = true }
        var q: [String: String?] = ["sort": sort.rawValue, "q": search.isEmpty ? nil : search, "limit": "1000"]
        switch place {
        case .inbox: q["view"] = "inbox"
        case .today: q["view"] = "today"
        case .upcoming: q["view"] = "upcoming"; q["sort"] = sort == .smart ? TodoSort.due.rawValue : sort.rawValue
        case .all: q["view"] = "all"
        case .completed: q["view"] = "completed"; q["sort"] = "due_at"
        case .project(let id): q["view"] = "all"; q["project_id"] = String(id)
        }
        do {
            async let t: [TaskItem] = api.get("/tasks", query: q)
            async let p: [TodoProject] = api.get("/tasks/projects")
            async let o: TaskOverview = api.get("/tasks/overview")
            let (tl, pl, ov) = try await (t, p, o)
            withAnimation(Motion.or(.snappy)) {
                tasks = tl
                justCompleted.subtract(justCompleted.filter { id in !tl.contains { $0.id == id } })
            }
            projects = pl
            overview = ov
            stats = try? await api.get("/tasks/stats")
            if let id = selectedId, let fresh = tl.first(where: { $0.id == id }) {
                detached = nil
                _ = fresh
            } else if let id = selectedId {
                detached = try? await api.get("/tasks/\(id)")
                if detached == nil { selectedId = nil }
            }
            if case .project(let id) = place, !pl.contains(where: { $0.id == id }) { place = .inbox }
            error = nil
            retryAction = nil
            loadFailed = false
        } catch is CancellationError {
        } catch {
            if tasks.isEmpty { loadFailed = true }
            fail("load your tasks", error, next: "Check that sudoAI’s backend is running, then try again.") { store in
                Task { await store.load() }
            }
        }
    }

    /// Shows what failed and what to do next, then the system detail ("Couldn’t X. Try again in a moment. (…)").
    func fail(_ what: String, _ error: Error, next: String = "Try again in a moment.", retry: ((TodoStore) -> Void)? = nil) {
        self.error = "Couldn’t \(what). \(next) (\(error.localizedDescription))"
        retryAction = retry
    }

    func dismissError() { error = nil; retryAction = nil }

    private func changed() {
        onChange()  // bumps DataEvents → reload here and on the Dashboard
    }

    /// Runs a change; on failure the banner names `what` failed and Try Again runs it again.
    private func run(_ what: String, _ work: @escaping () async throws -> Void) {
        Task {
            do { try await work(); changed() } catch {
                fail(what, error) { $0.run(what, work) }
            }
        }
    }

    // MARK: Task actions

    func toggle(_ task: TaskItem) {
        guard let api else { return }
        if task.isDone {
            run("reopen “\(task.title)”") {
                let _: TaskItem = try await api.post("/tasks/\(task.id)/reopen", [String: String]())
            }
            return
        }
        withAnimation(Motion.or(.spring(response: 0.3, dampingFraction: 0.6))) { _ = justCompleted.insert(task.id) }
        Task {
            do {
                let _: TaskItem = try await api.post("/tasks/\(task.id)/complete", [String: String]())
                try? await Task.sleep(for: .milliseconds(650))  // let the tick animation play
                toast = UndoToastData(message: "Completed “\(task.title)”" + (task.repeat != nil ? " — next one added" : "")) { [weak self] in
                    self?.reopen(task)
                }
                changed()
            } catch {
                justCompleted.remove(task.id)
                fail("mark “\(task.title)” done", error) { $0.toggle(task) }
            }
        }
    }

    func reopen(_ task: TaskItem) {
        guard let api else { return }
        justCompleted.remove(task.id)
        run("reopen “\(task.title)”") { let _: TaskItem = try await api.post("/tasks/\(task.id)/reopen", [String: String]()) }
    }

    func timer(_ task: TaskItem, _ action: String) {
        guard let api else { return }
        run(action == "start" ? "start the timer" : "pause the timer") {
            let _: TaskItem = try await api.post("/tasks/\(task.id)/\(action)", [String: String]())
        }
    }

    /// PATCH only the given fields (nil clears a field).
    func update(_ id: Int, _ fields: [String: JSONValue]) {
        guard let api else { return }
        // optimistic for snappy pickers; the reload confirms it
        if let i = tasks.firstIndex(where: { $0.id == id }) { apply(fields, to: &tasks[i]) }
        run("save the change") { let _: TaskItem = try await api.patch("/tasks/\(id)", JSONValue.object(fields)) }
    }

    private func apply(_ f: [String: JSONValue], to t: inout TaskItem) {
        if case .string(let v)? = f["title"] { t.title = v }
        if case .string(let v)? = f["priority"], let p = Priority(rawValue: v) { t.priority = p }
        if let v = f["project_id"] { if case .int(let id) = v { t.projectId = id; t.project = project(id).map {
            ProjectRef(id: $0.id, name: $0.name, icon: $0.icon, color: $0.color) } } else { t.projectId = nil; t.project = nil } }
    }

    func setDue(_ task: TaskItem, _ date: Date?, hasTime: Bool) {
        update(task.id, ["due_at": date.map { .string(ISO8601DateFormatter().string(from: $0)) } ?? .null,
                         "due_has_time": date == nil ? .null : (hasTime ? .null : .bool(false))])
    }

    /// Quick due-date shortcuts for menus: today / tomorrow / next week (no time), or none.
    func quickDue(_ task: TaskItem, days: Int?) {
        guard let days else { setDue(task, nil, hasTime: false); return }
        let cal = AppTime.calendar
        let d = cal.date(byAdding: .day, value: days, to: cal.startOfDay(for: .now))!
        setDue(task, d, hasTime: false)
    }

    func move(_ task: TaskItem, to projectId: Int?) {
        update(task.id, ["project_id": projectId.map { .int($0) } ?? .null])
        let name = projectId.flatMap { project($0)?.name } ?? "Inbox"
        toast = UndoToastData(message: "Moved to \(name)", icon: "folder") { [weak self] in
            self?.update(task.id, ["project_id": task.projectId.map { .int($0) } ?? .null])
        }
    }

    func duplicate(_ task: TaskItem) {
        guard let api else { return }
        run("duplicate “\(task.title)”") {
            let copy: TaskItem = try await api.post("/tasks/\(task.id)/duplicate", [String: String]())
            self.selectedId = copy.id
        }
    }

    func delete(_ task: TaskItem) {
        guard let api else { return }
        Task {
            do {
                let r: RestoreRef = try await api.deleting("/tasks/\(task.id)")
                if selectedId == task.id { selectedId = nil; detached = nil }
                withAnimation(Motion.or(.snappy)) { tasks.removeAll { $0.id == task.id } }
                toast = UndoToastData(message: "Deleted “\(task.title)”", icon: "trash") { [weak self] in
                    self?.restore(r.restoreId)
                }
                changed()
            } catch { fail("delete “\(task.title)”", error) { $0.delete(task) } }
        }
    }

    private func restore(_ id: Int) {
        guard let api else { return }
        run("restore the task") {
            let t: TaskItem = try await api.post("/tasks/restore/\(id)", [String: String]())
            self.selectedId = t.id
        }
    }

    /// Drag to reorder: saves the new order of the whole visible list and switches to manual sorting.
    func reorder(from source: IndexSet, to destination: Int) {
        guard let api else { return }
        var list = visible
        list.move(fromOffsets: source, toOffset: destination)
        let ids = list.map(\.id)
        withAnimation(Motion.or(.snappy)) {
            tasks.sort { (ids.firstIndex(of: $0.id) ?? .max) < (ids.firstIndex(of: $1.id) ?? .max) }
        }
        sort = .manual
        run("save the new order") { let _: [String: Bool] = try await api.post("/tasks/reorder", ["ids": ids]) }
    }

    // MARK: Create

    /// Creates a task from quick add text plus any fields chosen in the popover (they win over the text).
    /// Returns an error message to show in the popover, or nil when the task was added.
    func create(text: String, notes: String = "", due: Date?, dueHasTime: Bool, priority: Priority?,
                projectId: Int??) async -> String? {
        guard let api else { return nil }
        do {
            let p: ParsedTask = try await api.post("/tasks/parse", ["text": text])
            var body: [String: JSONValue] = ["title": .string(String(p.title.prefix(300)))]
            let n = notes.trimmingCharacters(in: .whitespacesAndNewlines)
            if !n.isEmpty { body["description"] = .string(n) }
            var finalDue = due ?? p.dueAt
            if finalDue == nil, place == .today {  // added from Today: due today (no time)
                finalDue = AppTime.calendar.startOfDay(for: .now)
                body["due_has_time"] = .bool(false)
            }
            if let d = finalDue {
                body["due_at"] = .string(ISO8601DateFormatter().string(from: d))
                let timed = due != nil ? dueHasTime : (p.dueHasTime != false)
                if !timed { body["due_has_time"] = .bool(false) }
            }
            body["priority"] = .string((priority ?? p.priority ?? .medium).rawValue)
            let proj: Int? = projectId ?? (p.projectId ?? place.projectId)
            if let proj { body["project_id"] = .int(proj) }
            if !p.tags.isEmpty { body["tags"] = .array(p.tags.map { .string($0) }) }
            if let r = p.repeat { body["repeat"] = .string(r) }
            if let n = p.repeatEvery { body["repeat_every"] = .int(n) }
            let t: TaskItem = try await api.post("/tasks", JSONValue.object(body))
            selectedId = t.id
            changed()
            return nil
        } catch {
            return "Couldn’t add the task. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    // MARK: Subtasks

    func addSubtasks(_ task: TaskItem, _ titles: [String]) {
        guard let api, !titles.isEmpty else { return }
        run(titles.count == 1 ? "add the step" : "add the steps") {
            let _: TaskItem = try await api.post("/tasks/\(task.id)/subtasks", ["titles": titles])
        }
    }

    func setSubtask(_ task: TaskItem, _ sub: Subtask, done: Bool? = nil, title: String? = nil) {
        guard let api else { return }
        var body: [String: JSONValue] = [:]
        if let done { body["done"] = .bool(done) }
        if let title { body["title"] = .string(title) }
        run("update the step “\(sub.title)”") {
            let t: TaskItem = try await api.patch("/tasks/\(task.id)/subtasks/\(sub.id)", JSONValue.object(body))
            if done == true, t.isDone, !task.isDone {
                self.toast = UndoToastData(message: "All steps done — “\(t.title)” completed") { [weak self] in
                    self?.setSubtask(t, sub, done: false)
                }
            }
        }
    }

    func deleteSubtask(_ task: TaskItem, _ sub: Subtask) {
        guard let api else { return }
        run("delete the step “\(sub.title)”") { let _: TaskItem = try await api.deleting("/tasks/\(task.id)/subtasks/\(sub.id)") }
    }

    // MARK: Projects

    func saveProject(id: Int?, name: String, icon: String, color: String) async -> String? {
        guard let api else { return nil }
        let body: [String: JSONValue] = ["name": .string(name), "icon": .string(icon), "color": .string(color)]
        do {
            if let id {
                let _: TodoProject = try await api.patch("/tasks/projects/\(id)", JSONValue.object(body))
            } else {
                let p: TodoProject = try await api.post("/tasks/projects", JSONValue.object(body))
                place = .project(p.id)
            }
            changed()
            return nil
        } catch { return "Couldn’t save the project. Check the name, then try again. (\(error.localizedDescription))" }
    }

    func deleteProject(_ p: TodoProject, deleteTasks: Bool) {
        guard let api else { return }
        if place == .project(p.id) { place = .inbox }
        run("delete the project “\(p.name)”") {
            let r: ProjectDeleteResult = try await api.deleting("/tasks/projects/\(p.id)",
                                                                query: ["delete_tasks": deleteTasks ? "true" : "false"])
            let message: String.LocalizationValue = r.tasks == 0 ? "Deleted project “\(p.name)”"
                : deleteTasks ? "Deleted project “\(p.name)” and its ^[\(r.tasks) task](inflect: true)"
                : "Deleted project “\(p.name)” — ^[\(r.tasks) task](inflect: true) moved to Inbox"
            self.toast = UndoToastData(message: String(AttributedString(localized: message).characters),
                                       icon: "trash", undo: nil)
        }
    }
}

