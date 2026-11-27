import AppKit
import SwiftUI

/// App colours. One background for every section, separated by grey lines.
/// Light mode uses the standard macOS colours until proper themes arrive.
enum Theme {
    /// #1E222A (Display P3) in dark mode.
    static let background = Color(nsColor: NSColor(name: "sudoBackground") { appearance in
        isDark(appearance)
            ? NSColor(displayP3Red: 0x1E / 255.0, green: 0x22 / 255.0, blue: 0x2A / 255.0, alpha: 1)
            : .windowBackgroundColor
    })

    /// Grey dividing lines and card outlines.
    static let line = Color(nsColor: NSColor(name: "sudoLine") { appearance in
        isDark(appearance) ? NSColor(white: 1, alpha: 0.13) : NSColor(white: 0, alpha: 0.13)
    })

    private static func isDark(_ a: NSAppearance) -> Bool {
        a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    }
}

/// A 1-pt grey line (horizontal by default).
struct ThemeLine: View {
    var vertical = false
    var body: some View {
        Rectangle().fill(Theme.line).frame(width: vertical ? 1 : nil, height: vertical ? nil : 1)
    }
}

extension View {
    /// Lists and forms show the app background instead of their own.
    func themedScroll() -> some View { scrollContentBackground(.hidden) }

    /// Grey line along the top of a column (just under the toolbar), plus optional breathing room.
    func topLine(spacing: CGFloat = 0) -> some View {
        safeAreaInset(edge: .top, spacing: 0) {
            VStack(spacing: 0) {
                ThemeLine()
                if spacing > 0 { Color.clear.frame(height: spacing) }
            }
        }
    }
}
