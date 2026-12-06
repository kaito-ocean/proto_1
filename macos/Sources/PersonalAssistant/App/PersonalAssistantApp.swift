import AppKit
import SwiftUI

struct PersonalAssistantApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @AppStorage("appearance") private var appearance = Appearance.dark.rawValue
    @AppStorage("remindersPanelOpen") private var remindersOpen = false

    var body: some Scene {
        WindowGroup("proto_1", id: "main") {
            RootView()
                .environment(delegate.backend)
                .environment(delegate.events)
                .environment(delegate.habitTimer)
                .modifier(AppTimeEnvironment(version: delegate.events.timeVersion))
                .modifier(StyleEnvironment(appearance: appearance))
                // With the Reminders panel open the window needs room for it too, or every page with its own
                // sidebar (To-Do, Chat, Notes, School, Users) is squeezed and clipped.
                .frame(minWidth: remindersOpen ? 1240 : 960, minHeight: 620)
        }
        .defaultSize(width: 1240, height: 800)
        .commands { AppCommands() }
        // Menu bar icon: the assistant keeps working when the window is closed (Settings → Daily Assistant).
        MenuBarExtra {
            MenuBarContent()
                .environment(delegate.backend)
                .environment(delegate.events)
                .environment(delegate.habitTimer)
        } label: {
            MenuBarIcon()
        }
    }
}

/// Finds the app's main window wherever it is — behind other apps, minimized, or created but never put on
/// screen (which happened after relaunches) — and brings it to the front. False if there is none.
@MainActor
enum MainWindow {
    /// SwiftUI's "open the main window" action, registered by the menu-bar icon (which always exists), so the
    /// app can make a new window when none is open (Dock click, menu, launch with the window closed).
    static var opener: (() -> Void)?

    /// Bring the window forward, or open a new one if there's none.
    static func show() {
        if !bringToFront() { NSApp.activate(); opener?() }
    }

    @discardableResult
    static func bringToFront() -> Bool {
        NSApp.activate()
        // Only the real main window (SwiftUI names it "main-…"): helper windows (menu bar, status item) don't count,
        // otherwise a reopen with no window open would "succeed" on an invisible window and show nothing.
        guard let w = NSApp.windows.first(where: { $0.identifier?.rawValue.hasPrefix("main") == true })
        else { return false }
        if w.isMiniaturized { w.deminiaturize(nil) }
        w.makeKeyAndOrderFront(nil)
        w.orderFrontRegardless()
        return true
    }
}

/// The menu-bar icon. It exists for the whole life of the app, so it registers the window opener.
private struct MenuBarIcon: View {
    @Environment(\.openWindow) private var openWindow

    /// The app's robot logo as a menu-bar template image (the system tints it for light/dark menu bars).
    static let robot: NSImage = {
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { _ in
            let u: CGFloat = 0.18  // 100-unit drawing scaled to 18 pt
            func r(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect { NSRect(x: x * u, y: y * u, width: w * u, height: h * u) }
            NSColor.black.setFill()
            NSBezierPath(roundedRect: r(47, 72, 6, 12), xRadius: 3 * u, yRadius: 3 * u).fill()
            NSBezierPath(ovalIn: r(42, 82, 16, 16)).fill()
            NSBezierPath(roundedRect: r(2, 34, 10, 24), xRadius: 4 * u, yRadius: 4 * u).fill()
            NSBezierPath(roundedRect: r(88, 34, 10, 24), xRadius: 4 * u, yRadius: 4 * u).fill()
            let face = NSBezierPath(roundedRect: r(10, 14, 80, 62), xRadius: 18 * u, yRadius: 18 * u)
            face.append(NSBezierPath(ovalIn: r(26, 40, 16, 16)))
            face.append(NSBezierPath(ovalIn: r(58, 40, 16, 16)))
            face.windingRule = .evenOdd
            face.fill()
            return true
        }
        image.isTemplate = true
        return image
    }()
    var body: some View {
        Image(nsImage: Self.robot)
            .onAppear { MainWindow.opener = { openWindow(id: "main") } }
    }
}

private struct MenuBarContent: View {
    @Environment(\.openWindow) private var openWindow
    @Environment(BackendManager.self) private var backend
    @Environment(DataEvents.self) private var events

    var body: some View {
        Button("Open proto_1") {
            MainWindow.show()
        }
        if events.unreadReminders > 0 { Text("\(events.unreadReminders) unread reminders") }
        Divider()
        Button("Morning Briefing Now") { run("morning") }
        Button("Check In Now") { run("checkin") }
        Divider()
        Button("Quit proto_1") { NSApp.terminate(nil) }.keyboardShortcut("q")
    }

    private func run(_ what: String) {
        guard let api = backend.api else { return }
        Task { let _: AssistantMessage? = try? await api.post("/assistant/run/\(what)", [String: String]()) }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let backend = BackendManager()
    let events = DataEvents()
    let habitTimer = HabitTimerStore()
    let notifier = DesktopNotifier()

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Needed when running the raw executable from Xcode/SwiftPM (no .app bundle yet).
        NSApp.setActivationPolicy(.regular)
        NSApp.activate()
        // Make sure the window really appears on launch (it could be created without being put on screen).
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainWindow.show() }
        TitleBarDoubleClick.install()
        backend.onReady = { [events, notifier] api in
            await NotionSecrets.handOver(to: api)
            await GoogleSecrets.handOver(to: api)
            await TelegramSecrets.handOver(to: api)
            await CanvasSecrets.handOver(to: api)
            await AgentSecrets.handOver(to: api)
            notifier.start(api: api)
            WeatherLocation.shared.start(api: api)  // the Mac's location for weather, if allowed
            if let s: AllSettings = try? await api.get("/settings") { events.applyTime(s.general) }
            TimeZoneWatcher.start(api: api, events: events)
            WindowRedraw.start()
        }
        Task { await backend.start() }
    }

    /// Clicking the Dock icon: show the existing window (wherever it is); only make a new one if there's none.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        MainWindow.show()
        return false
    }

    /// With "Keep running in the menu bar" on (default), closing the window leaves the assistant working.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { !BackgroundPrefs.keepRunning }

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

/// Applies the chosen theme (Settings → General → Appearance) to the whole window. Changing it re-renders every
/// screen, so all design-system tokens pick up the new values at once.
private struct StyleEnvironment: ViewModifier {
    let appearance: String
    @AppStorage(AppStyle.key) private var style = AppStyle.standard.rawValue
    @Environment(\.colorSchemeContrast) private var contrast

    func body(content: Content) -> some View {
        let s = AppStyle(rawValue: style) ?? .standard
        AppStyle.current = s  // tokens read this while the views below render
        return content
            .id(s)
            .tint(Theme.accent)
            .accentColor(Theme.accent)  // older API that macOS still uses for some list selections
            .fontDesign(AppStyle.isTerminal ? .monospaced : .default)
            .foregroundStyle(Theme.textPrimary)
            .preferredColorScheme(AppStyle.alwaysDark ? .dark : Appearance(rawValue: appearance)?.colorScheme)
            .overlay {
                // Scanlines and stars sit over the text: left out when Increase Contrast is on.
                switch contrast == .increased ? .standard : s {
                case .terminal, .terminalBlue: CRTOverlay().allowsHitTesting(false).ignoresSafeArea()
                case .orbit: StarfieldOverlay().allowsHitTesting(false).ignoresSafeArea()
                case .standard: EmptyView()
                }
            }
    }
}

/// Faint scanlines and a soft vignette for the Terminal theme. Purely visual; clicks pass through.
struct CRTOverlay: View {
    var body: some View {
        ZStack {
            Canvas { ctx, size in
                var y: CGFloat = 0
                while y < size.height {
                    ctx.fill(Path(CGRect(x: 0, y: y, width: size.width, height: 1)), with: .color(.black.opacity(0.18)))
                    y += 3
                }
            }
            RadialGradient(colors: [.clear, .black.opacity(0.35)], center: .center, startRadius: 380, endRadius: 1100)
            Theme.accent.opacity(0.025)  // a little phosphor glow over everything (amber or blue)
        }
        .drawingGroup()
    }
}

/// Orbit theme: a faint starfield and a soft blue-violet nebula over everything. Fixed star positions (seeded), so it
/// doesn't flicker; purely visual, clicks pass through.
struct StarfieldOverlay: View {
    var body: some View {
        ZStack {
            RadialGradient(colors: [Color(red: 0.35, green: 0.25, blue: 0.75).opacity(0.10), .clear],
                           center: .bottomLeading, startRadius: 40, endRadius: 900)
            RadialGradient(colors: [Theme.glow.opacity(0.06), .clear], center: .topTrailing, startRadius: 30, endRadius: 800)
            Canvas { ctx, size in
                var seed: UInt64 = 0x5EED
                func next() -> Double {
                    seed = seed &* 6364136223846793005 &+ 1442695040888963407
                    return Double(seed >> 33) / Double(1 << 31)
                }
                for _ in 0..<Int(size.width * size.height / 9000) {
                    let x = next() * size.width, y = next() * size.height
                    let r = next() < 0.92 ? 0.6 : 1.2
                    ctx.fill(Path(ellipseIn: CGRect(x: x, y: y, width: r, height: r)),
                             with: .color(.white.opacity(0.10 + next() * 0.25)))
                }
            }
            RadialGradient(colors: [.clear, .black.opacity(0.25)], center: .center, startRadius: 450, endRadius: 1200)
        }
        .drawingGroup()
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

/// Follows the Mac's time zone (Settings → General → "Set time zone automatically"). The backend reads the
/// Mac's zone itself; this just refreshes every screen the moment it changes (travel, or after waking up).
@MainActor
enum TimeZoneWatcher {
    private static var tokens: [NSObjectProtocol] = []
    private static var lastZone = TimeZone.current.identifier

    static func start(api: APIClient, events: DataEvents) {
        guard tokens.isEmpty else { return }
        let check = {
            Task { @MainActor in
                NSTimeZone.resetSystemTimeZone()
                let zone = TimeZone.current.identifier
                guard let s: AllSettings = try? await api.get("/settings") else { return }
                if zone != lastZone || s.general.timezone != AppTime.timeZone.identifier {
                    lastZone = zone
                    events.applyTime(s.general)
                }
            }
        }
        tokens.append(NotificationCenter.default.addObserver(
            forName: .NSSystemTimeZoneDidChange, object: nil, queue: .main) { _ in check() })
        tokens.append(NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in check() })
        tokens.append(NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in check() })
    }
}

/// After the Mac or its display wakes, or screens are connected/rearranged, macOS sometimes leaves parts of a
/// SwiftUI window undrawn (blank sidebar, missing headers, a stale scroll position) until something else changes.
/// This asks every window to lay out and redraw itself again at those moments.
@MainActor
enum WindowRedraw {
    private static var tokens: [NSObjectProtocol] = []

    static func start() {
        guard tokens.isEmpty else { return }
        let ws = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didWakeNotification, NSWorkspace.screensDidWakeNotification,
                     NSWorkspace.sessionDidBecomeActiveNotification] {
            tokens.append(ws.addObserver(forName: name, object: nil, queue: .main) { _ in schedule() })
        }
        tokens.append(NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { _ in schedule() })
        tokens.append(NotificationCenter.default.addObserver(
            forName: NSWindow.didExitFullScreenNotification, object: nil, queue: .main) { _ in schedule() })
        tokens.append(NotificationCenter.default.addObserver(
            forName: NSWindow.didEnterFullScreenNotification, object: nil, queue: .main) { _ in schedule() })
    }

    /// Now and again shortly after: right after wake the display may not be ready yet.
    private static func schedule() {
        Task { @MainActor in
            redraw()
            try? await Task.sleep(for: .seconds(1))
            redraw()
        }
    }

    private static func redraw() {
        for w in NSApp.windows where w.isVisible {
            guard let v = w.contentView else { continue }
            v.needsLayout = true
            v.setNeedsDisplay(v.bounds)
            for sub in v.subviews { sub.needsLayout = true; sub.setNeedsDisplay(sub.bounds) }
            w.layoutIfNeeded()
            w.displayIfNeeded()
        }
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

