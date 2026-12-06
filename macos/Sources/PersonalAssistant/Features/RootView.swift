import AppKit
import SwiftUI

/// Shows startup progress or errors until the backend is ready, then the main app.
struct RootView: View {
    @Environment(BackendManager.self) private var backend

    var body: some View {
        switch backend.state {
        case .ready:
            if let api = backend.api {
                MainView().environment(\.api, api)
            }
        case .idle, .starting:
            VStack(spacing: Space.lg) {
                ProgressView().controlSize(.large)
                Text(startingMessage).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .failed(let message):
            StartupErrorView(message: message)
        }
    }

    private var startingMessage: String {
        if case .starting(let m) = backend.state { return m }
        return "Starting…"
    }
}

private struct StartupErrorView: View {
    @Environment(BackendManager.self) private var backend
    let message: String

    var body: some View {
        VStack(spacing: Space.lg) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 40)).foregroundStyle(Theme.warning)
            Text("sudoAI couldn’t start its backend").font(.pageTitle)
            Text(message)
                .font(.secondaryText.monospaced()).foregroundStyle(.secondary)
                .textSelection(.enabled).multilineTextAlignment(.leading)
                .padding(Space.md).frame(maxWidth: 620, alignment: .leading)
                .insetBackground()
            HStack {
                Button("Try Again") { Task { await backend.retry() } }.keyboardShortcut(.defaultAction)
                Button("Show Logs") { NSWorkspace.shared.activateFileViewerSelecting([backend.logFile]) }
            }
        }
        .padding(Space.xxl)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

enum SidebarItem: String, CaseIterable, Identifiable, Hashable {
    case dashboard, dashboard2, dashboard3, assistant, dashboards, agent, schedule, tasks, school, academics, notes, video, habits, goals, users, settings
    var id: String { rawValue }

    /// Sidebar sections (Settings is pinned at the bottom; School is folded into Academics).
    static let groups: [(String, [SidebarItem])] = [
        ("Today", [.dashboard, .dashboard2, .dashboard3, .assistant, .dashboards, .agent]),
        ("Planning", [.schedule, .tasks, .habits, .goals]),
        ("Knowledge", [.academics, .notes]),
        ("Entertainment", [.video]),
        ("People", [.users]),
    ]

    var title: String {
        switch self {
        case .dashboard: "Dashboard"
        case .dashboard2: "Dashboard (OpenUI)"
        case .dashboard3: "Dashboard 3"
        case .assistant: "AI Assistant"
        case .dashboards: "AI Dashboards"
        case .agent: "Agent"
        case .schedule: "Calendar"
        case .tasks: "To-Do List"
        case .school: "School"
        case .academics: "Academics"
        case .notes: "Notes"
        case .habits: "Habits"
        case .goals: "Goals"
        case .users: "Users"
        case .video: "Video"
        case .settings: "Settings"
        }
    }

    var icon: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .dashboard2: "rectangle.3.group"
        case .dashboard3: "gauge.with.dots.needle.67percent"
        case .assistant: "sparkles"
        case .dashboards: "chart.bar.xaxis"
        case .agent: "cpu"
        case .schedule: "calendar"
        case .tasks: "checklist"
        case .school: "graduationcap"
        case .academics: "graduationcap"
        case .notes: "note.text"
        case .habits: "flame"
        case .goals: "target"
        case .users: "person.2"
        case .video: "play.rectangle"
        case .settings: "gearshape"
        }
    }
}

struct MainView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @Environment(HabitTimerStore.self) private var habitTimer
    @State private var selection: SidebarItem? = SidebarItem(rawValue: UserDefaults.standard.string(forKey: "lastSection") ?? "")
        .flatMap { $0 == .school ? .academics : $0 } ?? .dashboard  // reopen where you left off
    @State private var showQuickAdd = false
    @State private var agentApprovals = 0  // approvals waiting for you (badge on "Agent")
    @State private var selectedNote: Int?
    @AppStorage("remindersPanelOpen") private var remindersOpen = false
    @FocusState private var sidebarFocused: Bool

    var body: some View {
        NavigationSplitView {
            // The app's own rows (not a system List), so selection and icons follow the theme and groups never fold.
            // A plain stack (no scroll view: macOS adds a toolbar-sized gap to sidebar scroll views; 11 rows always fit).
            VStack(spacing: 0) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    ForEach(SidebarItem.groups, id: \.0) { title, items in
                        Text(title)
                            .font(.overline).foregroundStyle(Theme.textMuted)
                            .padding(.horizontal, Space.sm)
                            .padding(.top, title == SidebarItem.groups.first?.0 ? Space.xs : Space.md)
                            .padding(.bottom, Space.xxs)
                            .accessibilityAddTraits(.isHeader)
                        ForEach(items) { item in
                            SidebarRow(title: item.title, icon: item.icon, selected: selection == item,
                                       badge: item == .agent ? agentApprovals : 0,
                                       focused: sidebarFocused && selection == item) { selection = item }
                        }
                    }
                }
                .padding(.horizontal, Space.md)
                .padding(.vertical, Space.xs)
                // Like a system sidebar: Tab to it, then ↑/↓ moves between pages.
                .focusable()
                .focused($sidebarFocused)
                // No ring around the whole list: while it has keyboard focus, the selected row gets the ring instead.
                .focusEffectDisabled()
                .onMoveCommand(perform: moveSelection)
                Spacer(minLength: 0)
            }
            .frame(maxHeight: .infinity, alignment: .top)
            .background(Theme.sidebar)
            .topLine(spacing: Space.sm)  // grey line under the window controls, and room above "Dashboard"
            .safeAreaInset(edge: .bottom, spacing: 0) {
                // Pinned below the list so it always sits at the bottom of the sidebar.
                BottomBarButton(title: SidebarItem.settings.title, icon: SidebarItem.settings.icon,
                                selected: selection == .settings,
                                help: "Settings (⌘,)", background: Theme.sidebar) { selection = .settings }
            }
            .navigationSplitViewColumnWidth(min: 190, ideal: 210)
        } detail: {
            detail
                .environment(\.openUI, OpenUIContext(openSection: show))
                // minHeight 0: a page can never make the window's content taller than the window (that centred the
                // whole split view and hid the sidebar rows and page headers).
                .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .top)
                .background(Theme.background)
                .topLine()
                .solidToolbar()
                .toolbar {
                    ToolbarItem(placement: .principal) {
                        Button { showQuickAdd = true } label: {
                            HStack(spacing: Space.sm) {
                                Text("Create New")
                                Image(systemName: "plus")
                            }
                            .padding(.horizontal, Space.sm)
                        }
                        .buttonStyle(.bordered)
                        .help("Create a task, event, note or habit (⌘N)")  // shortcut: File › Create New
                    }
                    if #available(macOS 26.0, *) {
                        ToolbarSpacer(.flexible)  // pushes the bell to the right edge
                    }
                    ToolbarItem(placement: .primaryAction) {
                        HabitTimerPill { selection = .habits }
                    }
                    ToolbarItem(placement: .primaryAction) {
                        NotificationBell(panelOpen: $remindersOpen)
                    }
                }
        }
        .onChange(of: selection) { UserDefaults.standard.set(selection?.rawValue, forKey: "lastSection") }
        .focusedSceneValue(\.appNavigation, AppNavigation(go: show, createNew: { showQuickAdd = true },
                                                           toggleReminders: { remindersOpen.toggle() }))
        .inspector(isPresented: $remindersOpen) {
            ReminderPanel(isOpen: remindersOpen, open: show, close: { remindersOpen = false })
                .inspectorColumnWidth(min: 280, ideal: 340, max: 520)
        }
        .sheet(item: Binding(get: { habitTimer.recording }, set: { habitTimer.recording = $0 })) { s in RecordSessionSheet(session: s) }
        .task { await habitTimer.refresh(api) }  // a session left open before a restart comes back
        .sheet(isPresented: $showQuickAdd) {
            QuickAddSheet(openNote: { selectedNote = $0; selection = .notes })
        }
        // Reminder count: once a minute (the backend creates reminders every minute) and after any change.
        // Lives here, not in the toolbar, because toolbar items are rebuilt on every screen switch.
        .task(id: events.dataVersion) { await events.refreshUnread(api) }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(60))
                await events.refreshUnread(api)
            }
        }
        .task(id: events.dataVersion) {
            while !Task.isCancelled {
                struct Pending: Decodable { let pendingApprovals: Int }
                if let p: Pending = try? await api?.get("/agent/status"), p.pendingApprovals != agentApprovals {
                    agentApprovals = p.pendingApprovals
                }
                await Poll.wait(15)
            }
        }
    }

    private func moveSelection(_ direction: MoveCommandDirection) {
        let pages = AppCommands.pages
        guard let i = pages.firstIndex(of: selection ?? .dashboard) else { return }
        switch direction {
        case .up where i > 0: selection = pages[i - 1]
        case .down where i < pages.count - 1: selection = pages[i + 1]
        default: break
        }
    }

    /// Go to a page (Settings included: it's a page in this window).
    private func show(_ item: SidebarItem) { selection = item }

    @ViewBuilder private var detail: some View {
        switch selection ?? .dashboard {
        case .dashboard: DashboardView(openSection: show)
        // The same Dashboard rebuilt as an OpenUI page (web/src/pages/programs.ts, "home"); the native one is unchanged.
        case .dashboard2: WebChatView(page: "home", title: "Dashboard (OpenUI)", openSection: show)
        // A personal command centre built from scratch in OpenUI (web/src/dashboard3); no academics on it.
        case .dashboard3: WebChatView(page: "dashboard3", title: "Dashboard 3", openSection: show)
        case .assistant: WebChatView()  // the OpenUI web app (web/); ChatView is the previous native chat
        case .dashboards: WebChatView(page: "dashboards", title: "AI Dashboards")
        case .agent: AgentView()
        case .tasks: TodoView()
        case .settings: SettingsView()
        case .schedule: ScheduleView()
        case .school: AcademicsView(openNote: { selectedNote = $0; selection = .notes }, startTab: .classes)
        case .notes: NotesView(selected: $selectedNote)
        case .academics: AcademicsView(openNote: { selectedNote = $0; selection = .notes })
        case .habits: HabitsView()
        case .goals: WebChatView(page: "goals", title: "Goals")  // OpenUI page; GoalsView is the previous native one
        case .users: UsersView()
        case .video: VideoLibraryView()
        }
    }
}

