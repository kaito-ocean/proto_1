import SwiftUI

/// The To-Do List: navigation (smart lists + projects) · the list · the details panel.
struct TodoView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var store = TodoStore()
    @State private var editingProject: ProjectDraft?
    @State private var deletingProject: TodoProject?

    var body: some View {
        // Three panes when the window is wide enough. When it isn't (a small screen, half a screen, or the
        // Reminders panel open), the navigation column steps aside while a task is open and the details panel
        // narrows, so nothing is cut off at the window's edge.
        GeometryReader { geo in
            let detailsOpen = store.selected != nil
            let detailsWidth: CGFloat = geo.size.width >= 1000 ? 340 : 300
            let showNavigation = !detailsOpen || geo.size.width >= 216 + 1 + 420 + 1 + detailsWidth
            HStack(spacing: 0) {
                if showNavigation {
                    TodoNavigation(store: store, editProject: { editingProject = $0 }, deleteProject: { deletingProject = $0 })
                        .frame(width: 216)
                        .background(Theme.background)
                    Rectangle().fill(Theme.line).frame(width: 1)
                }
                TodoWorkspace(store: store)
                    .frame(minWidth: 0, maxWidth: .infinity)
                if let task = store.selected {
                    Rectangle().fill(Theme.line).frame(width: 1)
                    TodoInspector(store: store, task: task)
                        .id(task.id)
                        .frame(width: detailsWidth)
                        .transition(.slideIn(from: .trailing))
                }
            }
        }
        .animation(Motion.or(.snappy(duration: 0.25)), value: store.selectedId != nil)  // panel opening/closing only: moving between tasks (often by arrow keys) is instant
        .navigationTitle("To-Do List")
        .undoToast($store.toast)
        .task(id: reloadKey) {
            store.api = api
            store.onChange = { events.tasksChanged() }
            await store.load()
        }
        .sheet(item: $editingProject) { draft in ProjectEditor(store: store, draft: draft) }
        .confirmationDialog(deletingProject.map { "Delete “\($0.name)”?" } ?? "",
                            isPresented: Binding(get: { deletingProject != nil }, set: { if !$0 { deletingProject = nil } }),
                            titleVisibility: .visible, presenting: deletingProject) { p in
            Button("Keep Tasks (Move to Inbox)") { store.deleteProject(p, deleteTasks: false) }
                .keyboardShortcut(.defaultAction)
            Button("Delete Tasks Too", role: .destructive) { store.deleteProject(p, deleteTasks: true) }
            Button("Cancel", role: .cancel) {}
        } message: { p in
            let n = p.openCount + p.doneCount
            Text(n == 0 ? LocalizedStringKey("The project is empty.") : "It has ^[\(n) task](inflect: true). Keep them in Inbox, or delete them as well.")
        }
    }

    private var reloadKey: String {
        "\(store.place)|\(store.sort)|\(store.search)|\(events.tasksVersion)|\(events.timeVersion)"
    }
}

struct ProjectDraft: Identifiable {
    var id: Int?
    var name = ""
    var icon = "list.bullet"
    var color = "blue"
}

// MARK: - Navigation column

struct TodoNavigation: View {
    @Bindable var store: TodoStore
    let editProject: (ProjectDraft) -> Void
    let deleteProject: (TodoProject) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.xxs) {
                ForEach(TodoPlace.smart, id: \.self) { p in
                    SidebarRow(title: p.title, icon: p.icon, selected: store.place == p, count: store.count(p),
                               iconColor: p == .today ? EventColor.amber : nil) { select(p) }
                }
                HStack {
                    Overline("Projects")
                    Spacer()
                    IconButton(icon: "plus", help: "New project") {
                        editProject(ProjectDraft(color: EventColor.names[(store.projects.count + 1) % 10]))
                    }
                }
                .padding(.top, Space.lg).padding(.leading, Space.sm)
                if store.projects.isEmpty {
                    Text("Group tasks by area — University, Home, Work…")
                        .font(.captionText).foregroundStyle(Theme.textSecondary).padding(.horizontal, Space.sm)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(store.projects) { p in
                    SidebarRow(title: p.name, icon: p.symbol, selected: store.place == .project(p.id), count: p.openCount,
                               iconColor: p.tint) { select(.project(p.id)) }
                        .contextMenu {
                            Button("Edit Project…") {
                                editProject(ProjectDraft(id: p.id, name: p.name, icon: p.symbol, color: p.color ?? "blue"))
                            }
                            Divider()
                            Button("Delete Project…", role: .destructive) { deleteProject(p) }
                        }
                }
            }
            .padding(Space.sm)
        }
    }

    private func select(_ p: TodoPlace) {
        guard store.place != p else { return }
        store.place = p
        store.clearFilters()
        store.sort = p.projectId != nil || p == .inbox ? store.sort : .smart
        store.selectedId = nil
        store.detached = nil
    }
}

// MARK: - Workspace

struct TodoWorkspace: View {
    @Bindable var store: TodoStore
    @State private var quickAdd = false
    @State private var planning = false
    @State private var next: NextSuggestion?
    @State private var showNext = false
    @State private var thinking = false

    var body: some View {
        VStack(spacing: 0) {
            actions
            VStack(alignment: .leading, spacing: Layout.gap) {
                if let e = store.error, !store.loadFailed {
                    ErrorBanner(message: e, onDismiss: { store.dismissError() }, onRetry: store.retry)
                }
                if store.place == .today, let o = store.overview { OverviewStrip(overview: o, stats: store.stats) }
                listCard
            }
            .padding(.horizontal, Layout.page).padding(.bottom, Layout.page)
        }
        .sheet(isPresented: $planning) { PlanDaySheet(store: store) }
    }

    private var actions: some View {
        PageActions {
            SearchField(prompt: "Search tasks, notes, projects, tags", text: $store.search).frame(maxWidth: 260)
            filterMenu
            Menu {
                Picker("Sort", selection: $store.sort) {
                    ForEach(TodoSort.allCases) { Text($0.label).tag($0) }
                }
                .pickerStyle(.inline)
            } label: { Label("Sort: \(store.sort.label)", systemImage: "arrow.up.arrow.down") }
                .fixedSize()
                .disabled(store.place == .completed)
        } trailing: {
            if store.place == .today {
                Button { Task { await whatNext() } } label: {
                    LoadingLabel(title: "What Next?", icon: "arrow.forward.circle", loading: thinking)
                }
                    .secondaryAction()
                    .disabled(thinking)
                    .popover(isPresented: $showNext, arrowEdge: .bottom) { nextPopover }
                Button { planning = true } label: { Label("Plan My Day", systemImage: "sparkles") }.secondaryAction()
            }
            Button { quickAdd = true } label: { Label("New To-Do", systemImage: "plus") }
                .primaryAction()
                .keyboardShortcut("n", modifiers: [.command, .shift])
                .help("New To-Do (⇧⌘N)")
                .popover(isPresented: $quickAdd, arrowEdge: .bottom) { QuickAddPopover(store: store) }
        }
    }

    private var filterMenu: some View {
        Menu {
            Picker("Priority", selection: $store.priorityFilter) {
                Text("Any priority").tag(Priority?.none)
                ForEach(Priority.allCases.reversed()) { Text($0.label).tag(Priority?.some($0)) }
            }
            Picker("Due", selection: $store.dueFilter) {
                Text("Any date").tag(DueFilter?.none)
                ForEach(DueFilter.allCases) { Text($0.rawValue).tag(DueFilter?.some($0)) }
            }
            if store.place != .completed {
                Picker("Status", selection: $store.statusFilter) {
                    Text("Any status").tag(StatusFilter?.none)
                    ForEach(StatusFilter.allCases) { Text($0.rawValue).tag(StatusFilter?.some($0)) }
                }
            }
            if store.hasFilters { Divider(); Button("Clear Filters") { store.clearFilters() } }
        } label: {
            Label(store.hasFilters ? "Filtered" : "Filter",
                  systemImage: store.hasFilters ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle")
        }
        .fixedSize()
    }

    // MARK: list

    private var listCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Rectangle().fill(Theme.line).frame(height: 1)
            if store.loadFailed {
                failed.frame(maxHeight: .infinity)
            } else if !store.loaded {
                LoadingState(text: "Loading tasks…").frame(maxHeight: .infinity)
            } else if store.visible.isEmpty {
                empty.frame(maxHeight: .infinity)
            } else {
                TodoList(store: store, sections: sections)
            }
        }
        .frame(maxHeight: .infinity)
        .cardBackground()
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
            if let p = store.project(store.place.projectId) {
                Image(systemName: p.symbol).foregroundStyle(p.tint)
            }
            Text(store.title).font(.pageTitle).accessibilityAddTraits(.isHeader)
            Text(subtitle).font(.secondaryText).foregroundStyle(Theme.textSecondary).lineLimit(1)
            Spacer(minLength: 0)
            if store.loading && store.loaded {
                ProgressView().controlSize(.small).accessibilityLabel("Updating tasks")
            }
        }
        .padding(.horizontal, Layout.cardPadding).padding(.vertical, Space.md)
    }

    private var subtitle: String {
        let n = store.visible.count
        let word = store.place == .completed ? "completed" : "open"
        if store.place == .today { return AppTime.longDate(.now, year: false) + " · \(n) \(word)" }
        return "\(n) \(word)" + (store.hasFilters || !store.search.isEmpty ? " · filtered" : "")
    }

    /// Nothing has loaded: say so (never "Nothing due today"), with the reason and Try Again.
    private var failed: some View {
        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your tasks",
                   message: store.error, actionTitle: "Try Again") { store.retry?() }
            .onAppear { if let e = store.error { AccessibilityNotification.Announcement(e).post() } }
    }

    private var empty: some View {
        Group {
            if store.hasFilters {
                EmptyState(icon: "line.3.horizontal.decrease.circle", title: "No tasks match these filters",
                           message: store.search.isEmpty ? "Clear the filters to see every task in \(store.title)."
                                                         : "Nothing matches “\(store.search)” with these filters.",
                           actionTitle: "Clear Filters") { store.clearFilters() }
            } else if !store.search.isEmpty {
                EmptyState(icon: "magnifyingglass", title: "No results for “\(store.search)”",
                           message: "Try other words, or clear the search.",
                           actionTitle: "Clear Search") { store.search = "" }
            } else {
                switch store.place {
                case .today:
                    EmptyState(icon: "sun.max", title: "Nothing due today",
                               message: "Enjoy the free time, or pull something forward from Upcoming.",
                               actionTitle: "New To-Do") { quickAdd = true }
                case .inbox:
                    EmptyState(icon: "tray", title: "Inbox zero",
                               message: "New tasks without a project land here.", actionTitle: "New To-Do") { quickAdd = true }
                case .upcoming:
                    EmptyState(icon: "calendar", title: "Nothing scheduled ahead",
                               message: "Tasks with a future due date show up here, grouped by day.")
                case .completed:
                    EmptyState(icon: "checkmark.circle", title: "No completed tasks yet",
                               message: "Finished tasks are kept here so you can look back or reopen them.")
                case .all:
                    EmptyState(icon: "checklist", title: "No open tasks",
                               message: "Add one with New To-Do (⇧⌘N), or ask the AI Assistant.",
                               actionTitle: "New To-Do") { quickAdd = true }
                case .project:
                    EmptyState(icon: "folder", title: "No tasks in this project",
                               message: "Add one here, or move tasks in from their right-click menu.",
                               actionTitle: "New To-Do") { quickAdd = true }
                }
            }
        }
    }

    // MARK: sections

    private var sections: [TodoSection] {
        let items = store.visible
        let cal = AppTime.calendar
        switch store.place {
        case .today:
            guard store.sort == .smart else { return [TodoSection(id: "all", title: nil, tasks: items)] }
            // One pass sorts each task into its section (was: contains() on lists, slow with many tasks).
            var overdue: [TaskItem] = [], prio: [TaskItem] = [], scheduled: [TaskItem] = [], anytime: [TaskItem] = []
            for t in items {
                if t.isOverdue && !store.justCompleted.contains(t.id) { overdue.append(t) }
                else if t.priority.rank >= Priority.high.rank { prio.append(t) }
                else if !t.isDateOnly && t.dueAt != nil { scheduled.append(t) }
                else { anytime.append(t) }
            }
            scheduled.sort { ($0.dueAt ?? .distantFuture) < ($1.dueAt ?? .distantFuture) }
            return [TodoSection(id: "overdue", title: "Overdue", tint: Theme.danger, tasks: overdue),
                    TodoSection(id: "prio", title: "Priorities", tint: Theme.warning, tasks: prio),
                    TodoSection(id: "scheduled", title: "Scheduled Today", tasks: scheduled),
                    TodoSection(id: "anytime", title: "Anytime Today", tasks: anytime)].filter { !$0.tasks.isEmpty }
        case .upcoming:
            let groups = Dictionary(grouping: items) { cal.startOfDay(for: $0.dueAt ?? .distantFuture) }
            return groups.keys.sorted().map { day in
                TodoSection(id: "\(day.timeIntervalSince1970)", title: dayTitle(day), tasks: groups[day] ?? [])
            }
        case .completed:
            let groups = Dictionary(grouping: items) { cal.startOfDay(for: $0.completedAt ?? $0.updatedAt) }
            return groups.keys.sorted(by: >).map { day in
                TodoSection(id: "\(day.timeIntervalSince1970)", title: completedTitle(day), tasks: groups[day] ?? [])
            }
        default:
            return [TodoSection(id: "all", title: nil, tasks: items)]
        }
    }

    private func dayTitle(_ d: Date) -> String {
        let cal = AppTime.calendar
        let weekday = AppTime.date(d, weekday: true)
        if cal.isDateInTomorrow(d) { return "Tomorrow · \(weekday)" }
        if let days = cal.dateComponents([.day], from: cal.startOfDay(for: .now), to: d).day, days < 7 {
            return AppTime.format(d, .dateTime.weekday(.wide)) + " · " + AppTime.date(d)
        }
        return weekday
    }

    private func completedTitle(_ d: Date) -> String {
        let cal = AppTime.calendar
        if cal.isDateInToday(d) { return "Today" }
        if cal.isDateInYesterday(d) { return "Yesterday" }
        return AppTime.date(d, weekday: true)
    }

    private func whatNext() async {
        guard let api = store.api else { return }
        thinking = true
        defer { thinking = false }
        do {
            next = try await api.get("/tasks/what-next")
            store.dismissError()
            showNext = true
        } catch {
            store.fail("suggest what to do next", error, next: "Check that the local AI is running, then try again.") { _ in
                Task { await whatNext() }
            }
        }
    }

    private var nextPopover: some View {
        Card(plain: true) {
            Overline("Do this next")
            if let n = next, let id = n.taskId, let title = n.title {
                Text(title).font(.cardTitle).fixedSize(horizontal: false, vertical: true)
                Text(n.reason).font(.secondaryText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button("Open") { store.selectedId = id; showNext = false }.secondaryAction()
                    Button { if let t = store.tasks.first(where: { $0.id == id }) { store.timer(t, "start") }
                        store.selectedId = id; showNext = false
                    } label: { Label("Start Now", systemImage: "play.fill") }.primaryAction()
                }
                .padding(.top, Space.xs)
            } else {
                Text(next?.reason ?? "You’re all caught up.").font(.secondaryText).fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(width: 300)
    }
}

struct TodoSection: Identifiable {
    let id: String
    let title: String?
    var tint: Color? = nil
    let tasks: [TaskItem]
}

/// The task rows. Drag to reorder where the list has a manual order (Inbox, All, projects).
struct TodoList: View {
    @Bindable var store: TodoStore
    let sections: [TodoSection]

    var body: some View {
        List {
            ForEach(sections) { section in
                Section {
                    if canReorder {
                        ForEach(section.tasks) { row($0) }.onMove { store.reorder(from: $0, to: $1) }
                    } else {
                        ForEach(section.tasks) { row($0) }
                    }
                } header: {
                    if let title = section.title {
                        HStack(spacing: Space.xs) {
                            Text(title).font(.overline).textCase(.uppercase)
                                .foregroundStyle(section.tint ?? Theme.textSecondary)
                            Text("\(section.tasks.count)").font(.captionText.monospacedDigit()).foregroundStyle(Theme.textMuted)
                        }
                        .padding(.top, Space.sm)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(Text("\(title), ^[\(section.tasks.count) task](inflect: true)"))
                        .accessibilityAddTraits(.isHeader)
                    }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .environment(\.defaultMinListRowHeight, 1)
    }

    private var canReorder: Bool {
        store.place.reorderable && store.search.isEmpty && !store.hasFilters && sections.count == 1
    }

    private func row(_ t: TaskItem) -> some View {
        TodoRow(task: t, store: store)
            .listRowInsets(EdgeInsets(top: 1, leading: Space.sm, bottom: 1, trailing: Space.sm))
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
    }
}

// MARK: - Overview strip (Today)

struct OverviewStrip: View {
    let overview: TaskOverview
    let stats: TaskStats?

    var body: some View {
        // Greeting and numbers side by side when there's room; numbers wrap under the greeting in a narrow
        // workspace (details panel open, Reminders panel open), so nothing is squeezed or cut off.
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Space.lg) {
                greeting
                Spacer(minLength: Space.md)
                HStack(spacing: Space.lg) { chips }.fixedSize()
            }
            VStack(alignment: .leading, spacing: Space.sm) {
                greeting
                FlowLayout(spacing: Space.lg) { chips }
            }
        }
        .padding(.horizontal, Layout.cardPadding).padding(.vertical, Space.md)
        .cardBackground()
    }

    private var greeting: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(overview.greeting).font(.sectionTitle)
            Text(sentence).font(.secondaryText).foregroundStyle(Theme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var chips: some View {
        chip("\(overview.remainingToday)", "left today", icon: "circle", color: Theme.accent)
        if overview.overdue > 0 { chip("\(overview.overdue)", "overdue", icon: "exclamationmark.circle", color: Theme.danger) }
        chip("\(overview.doneToday)", "done today", icon: "checkmark.circle", color: Theme.success)
        if overview.weekTotal > 0 {
            HStack(spacing: Space.xs) {
                ZStack {
                    Circle().stroke(Theme.accent.opacity(0.2), lineWidth: 3)
                    Circle().trim(from: 0, to: max(0.001, Double(overview.weekDone) / Double(overview.weekTotal)))
                        .stroke(Theme.accent, style: StrokeStyle(lineWidth: 3, lineCap: .round)).rotationEffect(.degrees(-90))
                }
                .frame(width: 18, height: 18)
                Text("\(overview.weekDone) of \(overview.weekTotal) done this week").font(.captionText)
                    .foregroundStyle(Theme.textSecondary)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(overview.weekDone) of \(overview.weekTotal) tasks due this week done")
        }
        if let s = stats, s.trackedSeconds > 0 {
            chip(DurationText.text(seconds: s.trackedSeconds), "tracked", icon: "timer", color: Theme.info)
        }
    }

    private var sentence: String {
        let n = overview.remainingToday
        var text = n == 0 ? "Nothing left for today."
            : overview.highPriorityToday > 0
                ? String(AttributedString(localized: "^[\(n) task](inflect: true) for today, \(overview.highPriorityToday) high priority.").characters)
                : String(AttributedString(localized: "^[\(n) task](inflect: true) for today.").characters)
        if let d = overview.nextDeadline, let t = overview.nextDeadlineTitle {
            text += " Next: \(t) at \(AppTime.time(d))."
        }
        return text
    }

    private func chip(_ value: String, _ label: String, icon: String, color: Color) -> some View {
        HStack(spacing: Space.xs) {
            Image(systemName: icon).font(.system(size: IconSize.small, weight: .semibold)).foregroundStyle(color)
                .accessibilityHidden(true)
            Text(value).font(.metricSmall)
            Text(label).font(.captionText).foregroundStyle(Theme.textSecondary)
        }
        .accessibilityElement(children: .combine)
    }
}
