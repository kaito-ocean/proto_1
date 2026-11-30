import AppKit
import SwiftUI

/// Colour tokens — the only colours screens should use (see docs/DESIGN_SYSTEM.md).
/// Dark mode is the designed theme; Light mode maps every token to a matching light value.
/// Meanings are fixed: success = done/healthy, warning = needs attention, danger = overdue/failed/destructive,
/// info = neutral highlight. The accent is the macOS accent colour (system blue by default).
enum Theme {
    // MARK: Surfaces (back to front)

    /// Window and page background. #1E222A in dark mode.
    static let background = dynamic("sudoBackground", dark: rgb(0x1E, 0x22, 0x2A), light: .windowBackgroundColor)
    /// Sidebar column, a step darker so the navigation reads as its own area.
    static let sidebar = dynamic("sudoSidebar", dark: rgb(0x1A, 0x1D, 0x24), light: NSColor(white: 0.94, alpha: 1))
    /// Cards and panels: slightly lighter than the page.
    static let surface = dynamic("sudoSurface", dark: rgb(0x23, 0x28, 0x31), light: .white)
    /// Things inside a card (rows, chips, tiles, inputs).
    static let surfaceSecondary = dynamic("sudoSurface2", dark: rgb(0x2A, 0x2F, 0x39), light: NSColor(white: 0.955, alpha: 1))
    /// Popovers, menus and floating panels.
    static let elevated = dynamic("sudoElevated", dark: rgb(0x2E, 0x34, 0x3E), light: .white)

    // MARK: Lines

    /// Card outlines and list separators.
    static let border = dynamic("sudoBorder", dark: NSColor(white: 1, alpha: 0.09), light: NSColor(white: 0, alpha: 0.10))
    /// Dividing lines between page areas (toolbar, columns).
    static let line = dynamic("sudoLine", dark: NSColor(white: 1, alpha: 0.13), light: NSColor(white: 0, alpha: 0.13))

    // MARK: Text

    static let textPrimary = Color.primary
    static let textSecondary = Color.secondary
    static let textMuted = dynamic("sudoTextMuted", dark: NSColor(white: 1, alpha: 0.42), light: NSColor(white: 0, alpha: 0.40))

    // MARK: Meaning

    static let accent = Color.accentColor
    static let success = dynamic("sudoSuccess", dark: rgb(0x4C, 0xC3, 0x6A), light: rgb(0x2E, 0x9E, 0x4F))
    static let warning = dynamic("sudoWarning", dark: rgb(0xF2, 0xA1, 0x3B), light: rgb(0xC7, 0x77, 0x0E))
    static let danger = dynamic("sudoDanger", dark: rgb(0xF0, 0x5D, 0x5D), light: rgb(0xD0, 0x3A, 0x3A))
    static let info = dynamic("sudoInfo", dark: rgb(0x5A, 0xB4, 0xF0), light: rgb(0x1F, 0x7F, 0xC4))

    // MARK: States

    /// Hover background for rows and plain buttons.
    static let hover = dynamic("sudoHover", dark: NSColor(white: 1, alpha: 0.06), light: NSColor(white: 0, alpha: 0.05))
    /// Selected row / active segment background (accent-tinted).
    static let selected = Color.accentColor.opacity(0.16)
    /// Opacity for disabled content.
    static let disabledOpacity: Double = 0.45

    // MARK: helpers

    private static func rgb(_ r: Int, _ g: Int, _ b: Int) -> NSColor {
        NSColor(displayP3Red: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1)
    }

    private static func dynamic(_ name: String, dark: NSColor, light: NSColor) -> Color {
        Color(nsColor: NSColor(name: name) { a in a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? dark : light })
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
/// events with a category use the category's colour. (Data colours — separate from the meaning colours above.)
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
