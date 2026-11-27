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
                .modifier(AppTimeEnvironment(version: delegate.events.timeVersion))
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
        TitleBarDoubleClick.install()
        backend.onReady = { [events] api in
            await NotionSecrets.handOver(to: api)
            await GoogleSecrets.handOver(to: api)
            await TelegramSecrets.handOver(to: api)
            await CanvasSecrets.handOver(to: api)
            if let s: AllSettings = try? await api.get("/settings") { events.applyTime(s.general) }
        }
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

/// Date pickers and charts follow the app's time zone and week start too.
private struct AppTimeEnvironment: ViewModifier {
    let version: Int  // re-evaluated when settings change
    func body(content: Content) -> some View {
        content
            .environment(\.calendar, AppTime.calendar)
            .environment(\.timeZone, AppTime.timeZone)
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
    private(set) var timeVersion = 0  // bumps when time zone / week start / date order change
    private(set) var unreadReminders = 0

    /// One shared unread count for the bell (checked by MainView, not by each screen).
    func refreshUnread(_ api: APIClient?) async {
        struct Count: Decodable { let count: Int }
        if let c: Count = try? await api?.get("/notifications/unread_count") { unreadReminders = c.count }
    }
    func tasksChanged() { tasksVersion += 1; dataVersion += 1 }
    func dataChanged() { dataVersion += 1 }

    /// Apply Settings → General to every screen (dates, calendar, pickers).
    func applyTime(_ g: GeneralSettings) {
        AppTime.apply(timeZone: g.timezone, weekStart: g.weekStart, dateFormat: g.dateFormat)
        timeVersion += 1
        dataVersion += 1
    }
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

enum GoogleSecrets {
    struct Credentials: Encodable { let clientJson: String; let refreshToken: String? }

    /// Give the Keychain's Google client file and refresh token to a freshly started backend (no network).
    static func handOver(to api: APIClient) async {
        guard let client = KeychainStore.read(.googleClient) else { return }
        let body = Credentials(clientJson: client, refreshToken: KeychainStore.read(.googleRefreshToken))
        let _: GoogleStatus? = try? await api.put("/google/credentials", body)
    }
}

extension EnvironmentValues {
    @Entry var api: APIClient? = nil
}
