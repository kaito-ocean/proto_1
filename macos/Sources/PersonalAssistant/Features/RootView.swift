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
            VStack(spacing: 14) {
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
        VStack(spacing: 16) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 40)).foregroundStyle(.orange)
            Text("sudoAI couldn't start its backend").font(.title2.weight(.semibold))
            Text(message)
                .font(.callout.monospaced()).foregroundStyle(.secondary)
                .textSelection(.enabled).multilineTextAlignment(.leading)
                .padding(12).frame(maxWidth: 620, alignment: .leading)
                .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 10))
            HStack {
                Button("Try Again") { Task { await backend.retry() } }.keyboardShortcut(.defaultAction)
                Button("Show Logs") { NSWorkspace.shared.activateFileViewerSelecting([backend.logFile]) }
            }
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

enum SidebarItem: String, CaseIterable, Identifiable, Hashable {
    case dashboard, assistant, schedule, tasks, school, notes, habits, goals, settings
    var id: String { rawValue }

    var title: String {
        switch self {
        case .dashboard: "Dashboard"
        case .assistant: "AI Assistant"
        case .schedule: "My Schedule"
        case .tasks: "Tasks"
        case .school: "School"
        case .notes: "Notes"
        case .habits: "Habits"
        case .goals: "Goals"
        case .settings: "Settings"
        }
    }

    var icon: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .assistant: "sparkles"
        case .schedule: "calendar"
        case .tasks: "checklist"
        case .school: "graduationcap"
        case .notes: "note.text"
        case .habits: "flame"
        case .goals: "target"
        case .settings: "gearshape"
        }
    }
}

struct MainView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var selection: SidebarItem? = .dashboard
    @State private var showQuickAdd = false
    @State private var selectedNote: Int?

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                ForEach(SidebarItem.allCases.filter { $0 != .settings }) { item in
                    Label(item.title, systemImage: item.icon).tag(item)
                }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                // Pinned below the list so it always sits at the bottom of the sidebar.
                SidebarBottomButton(item: .settings, selected: selection == .settings) { selection = .settings }
            }
            .navigationSplitViewColumnWidth(min: 190, ideal: 210)
        } detail: {
            detail
                .toolbar {
                    ToolbarItem(placement: .primaryAction) {
                        NotificationBell { selection = $0 }
                    }
                    ToolbarItem(placement: .primaryAction) {
                        Button { showQuickAdd = true } label: { Label("Quick Add", systemImage: "plus") }
                            .keyboardShortcut("n", modifiers: [.command])
                            .help("Quick add (⌘N)")
                    }
                }
        }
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
    }

    @ViewBuilder private var detail: some View {
        switch selection ?? .dashboard {
        case .dashboard: DashboardView(openSection: { selection = $0 })
        case .assistant: ChatView()
        case .tasks: TasksView()
        case .settings: SettingsView()
        case .schedule: ScheduleView()
        case .school: SchoolView(openNote: { selectedNote = $0; selection = .notes })
        case .notes: NotesView(selected: $selectedNote)
        case .habits: HabitsView()
        case .goals: GoalsView()
        }
    }
}

private struct SidebarBottomButton: View {
    let item: SidebarItem
    let selected: Bool
    var action: () -> Void
    @State private var hovering = false

    var body: some View {
        VStack(spacing: 0) {
            Divider()
            Button(action: action) {
                Label(item.title, systemImage: item.icon)
                    .foregroundStyle(selected ? Color.white : Color.primary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 8).padding(.vertical, 6)
                    .background(selected ? Color.accentColor : hovering ? Color.primary.opacity(0.08) : .clear,
                                in: RoundedRectangle(cornerRadius: 6))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .keyboardShortcut(",", modifiers: .command)
            .help("Settings (⌘,)")
            .padding(.horizontal, 10).padding(.vertical, 8)
        }
    }
}
