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

extension Color {
    /// "#4285f4" -> Color (falls back to the accent colour).
    init(hex: String?) {
        guard let hex, hex.hasPrefix("#"), hex.count == 7, let v = Int(hex.dropFirst(), radix: 16) else {
            self = .accentColor
            return
        }
        self = Color(red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255, blue: Double(v & 0xFF) / 255)
    }
}

/// One colour per activity, the same everywhere (calendar, dashboard timeline, time breakdown).
/// Events with the same name share a colour (every "Sleep Time" matches); classes use their course; local
/// events with a category use the category's colour.
enum EventColor {
    static let palette: [Color] = [
        Color(red: 0.35, green: 0.56, blue: 0.98),   // blue
        Color(red: 0.66, green: 0.45, blue: 0.95),   // purple
        Color(red: 0.98, green: 0.58, blue: 0.24),   // orange
        Color(red: 0.94, green: 0.40, blue: 0.62),   // pink
        Color(red: 0.25, green: 0.78, blue: 0.70),   // teal
        Color(red: 0.42, green: 0.80, blue: 0.38),   // green
        Color(red: 0.98, green: 0.80, blue: 0.27),   // yellow
        Color(red: 0.47, green: 0.50, blue: 0.96),   // indigo
        Color(red: 0.93, green: 0.36, blue: 0.33),   // red
        Color(red: 0.31, green: 0.76, blue: 0.93),   // sky
        Color(red: 0.78, green: 0.60, blue: 0.43),   // brown
        Color(red: 0.55, green: 0.86, blue: 0.75),   // mint
    ]

    /// Stable across launches (unlike Swift's hashValue).
    static func forTitle(_ title: String) -> Color {
        let key = title.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).joined(separator: " ")
        var h: UInt64 = 1469598103934665603
        for b in key.utf8 { h = (h ^ UInt64(b)) &* 1099511628211 }
        return palette[Int(h % UInt64(palette.count))]
    }

    static func forCourse(_ id: Int?) -> Color { palette[((id ?? 0) * 5) % palette.count] }

    static func forCategory(_ c: String?) -> Color? {
        switch c?.lowercased() {
        case "study": palette[2]
        case "workout": palette[5]
        case "class": palette[0]
        case "personal": palette[3]
        case "work": palette[7]
        default: nil
        }
    }

    static func of(_ item: ScheduleItem) -> Color {
        if item.isClass { return forCourse(item.courseId) }
        if !item.isGoogle, let c = forCategory(item.category) { return c }
        return forTitle(item.title)
    }
}
