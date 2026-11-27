import AppKit
import SwiftUI

@main
struct PersonalAssistantApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @AppStorage("appearance") private var appearance = Appearance.dark.rawValue

    var body: some Scene {
        WindowGroup("sudoAI") {
            RootView()
                .environment(delegate.backend)
                .environment(delegate.events)
                .preferredColorScheme(Appearance(rawValue: appearance)?.colorScheme)
                .frame(minWidth: 960, minHeight: 620)
        }
        .defaultSize(width: 1240, height: 800)
        .commands {
            CommandGroup(replacing: .newItem) {}
        }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let backend = BackendManager()
    let events = DataEvents()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Needed when running the raw executable from Xcode/SwiftPM (no .app bundle yet).
        NSApp.setActivationPolicy(.regular)
        NSApp.activate()
        backend.onReady = { api in await NotionSecrets.handOver(to: api) }
        Task { await backend.start() }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// Delay quitting until the backend has shut down cleanly.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard backend.ownsProcess else { return .terminateNow }
        Task {
            await backend.stop()
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}

enum Appearance: String, CaseIterable, Identifiable {
    case system, dark, light
    var id: String { rawValue }
    var label: String { rawValue.capitalized }
    var colorScheme: ColorScheme? {
        switch self {
        case .system: nil
        case .dark: .dark
        case .light: .light
        }
    }
}

/// Lets one screen tell the others that data changed (e.g. quick-add on the dashboard).
@MainActor
@Observable
final class DataEvents {
    private(set) var tasksVersion = 0
    private(set) var dataVersion = 0  // anything else: events, courses, notes, habits, goals
    func tasksChanged() { tasksVersion += 1; dataVersion += 1 }
    func dataChanged() { dataVersion += 1 }
}

enum NotionSecrets {
    /// Give the Keychain's Notion token to a freshly started backend. No network check here,
    /// so startup works offline; Settings shows the real connection status.
    static func handOver(to api: APIClient) async {
        guard let token = KeychainStore.read(.notionToken) else { return }
        struct Body: Encodable { let token: String; let validate: Bool }
        let _: NotionStatus? = try? await api.put("/notion/token", Body(token: token, validate: false))
    }
}

extension EnvironmentValues {
    @Entry var api: APIClient? = nil
}
