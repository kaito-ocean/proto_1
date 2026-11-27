import AppKit

/// Double-clicking empty space in the window's top bar does what you chose in
/// System Settings → Desktop & Dock → "Double-click a window's title bar to": zoom (fill), minimise, or nothing.
///
/// macOS normally does this itself, but SwiftUI windows with custom toolbars can swallow the double-click.
/// We handle it here (and consume the click so macOS can't also act on it and undo our zoom).
/// Clicks on toolbar items (bell, Create new, filters…) are left alone.
@MainActor
enum TitleBarDoubleClick {
    private static var monitor: Any?

    static func install() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .leftMouseDown) { event in
            guard event.clickCount == 2, let window = event.window, isOnEmptyTitleBar(event, in: window) else {
                return event
            }
            perform(on: window)
            return nil
        }
    }

    private static func isOnEmptyTitleBar(_ event: NSEvent, in window: NSWindow) -> Bool {
        // contentLayoutRect is the part of the window not covered by the title bar / toolbar.
        guard event.locationInWindow.y >= window.contentLayoutRect.maxY else { return false }
        guard let frameView = window.contentView?.superview,
              let hit = frameView.hitTest(frameView.convert(event.locationInWindow, from: nil)) else { return true }
        var view: NSView? = hit
        while let v = view {
            let name = String(describing: type(of: v))
            if v is NSControl || name.contains("ToolbarItemViewer") || name.contains("ToolbarItem") { return false }
            view = v.superview
        }
        return true
    }

    private static func perform(on window: NSWindow) {
        switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize" {
        case "Minimize": window.miniaturize(nil)
        case "None": break
        default: window.zoom(nil)  // "Maximize"/"Fill": fill the screen; double-click again to restore
        }
    }
}
