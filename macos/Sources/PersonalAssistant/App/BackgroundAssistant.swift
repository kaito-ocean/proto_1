import AppKit
import ServiceManagement
import UserNotifications

/// macOS banners for the background assistant (briefings, suggestions, check-ins, reminders).
/// Polls the backend's desktop feed every 30 s; the backend decides what to show (settings, quiet hours).
@MainActor
final class DesktopNotifier {
    private var task: Task<Void, Never>?
    private var lastId: Int?
    private var authorized = false

    /// UNUserNotificationCenter only works inside a real .app bundle (not the raw SwiftPM executable).
    static var available: Bool { Bundle.main.bundleIdentifier != nil && Bundle.main.bundleURL.pathExtension == "app" }

    func start(api: APIClient) {
        task?.cancel()
        lastId = nil
        guard Self.available else { return }
        task = Task { [weak self] in
            await self?.requestPermission()
            while !Task.isCancelled {
                await self?.poll(api)
                try? await Task.sleep(for: .seconds(30))
            }
        }
    }

    func stop() { task?.cancel(); task = nil }

    private func requestPermission() async {
        let center = UNUserNotificationCenter.current()
        authorized = (try? await center.requestAuthorization(options: [.alert, .sound])) ?? false
    }

    private func poll(_ api: APIClient) async {
        let feed: DesktopFeed? = try? await api.get("/assistant/desktop_feed",
                                                    query: ["after_id": lastId.map { String($0) }])
        guard let feed else { return }
        if lastId != nil, authorized {
            for item in feed.items { post(item) }
        }
        lastId = max(feed.lastId, lastId ?? 0)
    }

    private func post(_ item: DesktopFeed.Item) {
        let content = UNMutableNotificationContent()
        content.title = item.title
        content.body = item.body
        content.sound = .default
        let request = UNNotificationRequest(identifier: "proto_1-\(item.id)", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }
}

/// "Open proto_1 when I log in" and "Keep running in the menu bar when the window is closed".
enum BackgroundPrefs {
    static let keepRunningKey = "keepRunningInMenuBar"

    static var keepRunning: Bool {
        get { UserDefaults.standard.object(forKey: keepRunningKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: keepRunningKey) }
    }

    static var openAtLogin: Bool { SMAppService.mainApp.status == .enabled }

    /// Registers proto_1 as a login item. Needs the installed app (/Applications); macOS may ask to allow it.
    static func setOpenAtLogin(_ on: Bool) throws {
        if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
    }
}
