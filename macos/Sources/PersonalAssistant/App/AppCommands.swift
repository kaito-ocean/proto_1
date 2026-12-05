import SwiftUI

/// What the menu bar can ask the main window to do. The window publishes it with `focusedSceneValue`, so the
/// commands work whenever the window is in front and are greyed out when it isn't (or the backend isn't ready).
struct AppNavigation {
    let go: (SidebarItem) -> Void
    let createNew: () -> Void
    let toggleReminders: () -> Void
}

extension FocusedValues {
    @Entry var appNavigation: AppNavigation? = nil
}

/// The app's menu bar: File › Create New, Go › each page (⌘1–⌘9), View › Show Sidebar and Reminders, and
/// "Settings…" in the app menu (⌘,), which opens the Settings page in the main window. These were only toolbar and
/// sidebar buttons before, so the
/// keyboard shortcuts couldn't be discovered and didn't work from the menu.
struct AppCommands: Commands {
    @FocusedValue(\.appNavigation) private var nav

    /// Pages in sidebar order; the first nine get ⌘1–⌘9.
    static let pages: [SidebarItem] = SidebarItem.groups.flatMap(\.1)

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button("Create New…") { nav?.createNew() }
                .keyboardShortcut("n", modifiers: .command)
                .disabled(nav == nil)
        }
        CommandGroup(replacing: .appSettings) {
            Button("Settings…") { nav?.go(.settings) }
                .keyboardShortcut(",", modifiers: .command)
                .disabled(nav == nil)
        }
        SidebarCommands()
        CommandGroup(after: .sidebar) {
            Button("Show Reminders") { nav?.toggleReminders() }
                .keyboardShortcut("r", modifiers: [.command, .option])
                .disabled(nav == nil)
        }
        CommandMenu("Go") {
            ForEach(Array(Self.pages.enumerated()), id: \.element) { i, page in
                if i < 9 {
                    Button(page.title) { nav?.go(page) }
                        .keyboardShortcut(KeyEquivalent(Character(String(i + 1))), modifiers: .command)
                        .disabled(nav == nil)
                } else {
                    Button(page.title) { nav?.go(page) }.disabled(nav == nil)
                }
            }
        }
    }
}
