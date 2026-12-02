import AppKit
import SwiftUI

/// The app's visual theme (Settings → General → Appearance). Default is the standard sudoAI look; Terminal is an
/// amber-on-black retro terminal (monospaced type, dashed outlines, square corners, faint CRT scanlines).
enum AppStyle: String, CaseIterable, Identifiable, Sendable {
    case standard, terminal
    var id: String { rawValue }
    var label: String { self == .standard ? "Default" : "Terminal" }

    static let key = "appTheme"
    /// Set at launch and whenever the setting changes (the root view re-renders everything on change).
    nonisolated(unsafe) static var current: AppStyle =
        AppStyle(rawValue: UserDefaults.standard.string(forKey: key) ?? "") ?? .standard
    static var isTerminal: Bool { current == .terminal }
}

/// Colour tokens — the only colours screens should use (see docs/DESIGN_SYSTEM.md).
/// Default theme: dark first, with matching Light mode values. Terminal theme: one amber phosphor palette (always dark).
/// Meanings are fixed in both: success = done/healthy, warning = needs attention, danger = overdue/failed/destructive,
/// info = neutral highlight. The accent is the macOS accent colour in Default and amber in Terminal.
enum Theme {
    private static var t: Bool { AppStyle.isTerminal }

    // MARK: Surfaces (back to front)

    /// Window and page background. #1E222A in dark mode; near-black in Terminal.
    static var background: Color { t ? hex(0x0E0B06) : _background }
    /// Sidebar column, a step darker so the navigation reads as its own area.
    static var sidebar: Color { t ? hex(0x0A0804) : _sidebar }
    /// Cards and panels: slightly lighter than the page.
    static var surface: Color { t ? hex(0x14100A) : _surface }
    /// Things inside a card (rows, chips, tiles, inputs).
    static var surfaceSecondary: Color { t ? hex(0x1D170E) : _surface2 }
    /// Popovers, menus and floating panels.
    static var elevated: Color { t ? hex(0x221B10) : _elevated }

    // MARK: Lines

    /// Card outlines and list separators.
    static var border: Color { t ? amber.opacity(0.42) : _border }
    /// Dividing lines between page areas (toolbar, columns).
    static var line: Color { t ? amber.opacity(0.30) : _line }

    // MARK: Text

    static var textPrimary: Color { t ? amber : .primary }
    static var textSecondary: Color { t ? amber.opacity(0.72) : .secondary }
    static var textMuted: Color { t ? amber.opacity(0.48) : _muted }

    // MARK: Meaning

    static var accent: Color { t ? amber : .accentColor }
    /// Text and icons on an accent fill (selected sidebar item, primary buttons).
    static var onAccent: Color { t ? hex(0x0E0B06) : .white }
    // Meaning colours come from the data palette (one colour system): green, orange, red, blue.
    static var success: Color { EventColor.green }
    static var warning: Color { EventColor.orange }
    static var danger: Color { EventColor.red }
    static var info: Color { EventColor.blue }

    // MARK: States

    /// Hover background for rows and plain buttons.
    static var hover: Color { t ? amber.opacity(0.10) : _hover }
    /// Selected row / active segment background (accent-tinted).
    static var selected: Color { accent.opacity(0.16) }
    /// Opacity for disabled content.
    static let disabledOpacity: Double = 0.45

    /// The Terminal theme's phosphor amber.
    static let amber = Color(nsColor: NSColor(displayP3Red: 1.0, green: 0.69, blue: 0.16, alpha: 1))

    // MARK: Default theme values (dark / light)

    private static let _background = dynamic("sudoBackground", dark: rgb(0x1E, 0x22, 0x2A), light: .windowBackgroundColor)
    private static let _sidebar = dynamic("sudoSidebar", dark: rgb(0x1A, 0x1D, 0x24), light: NSColor(white: 0.94, alpha: 1))
    private static let _surface = dynamic("sudoSurface", dark: rgb(0x23, 0x28, 0x31), light: .white)
    private static let _surface2 = dynamic("sudoSurface2", dark: rgb(0x2A, 0x2F, 0x39), light: NSColor(white: 0.955, alpha: 1))
    private static let _elevated = dynamic("sudoElevated", dark: rgb(0x2E, 0x34, 0x3E), light: .white)
    private static let _border = dynamic("sudoBorder", dark: NSColor(white: 1, alpha: 0.09), light: NSColor(white: 0, alpha: 0.10))
    private static let _line = dynamic("sudoLine", dark: NSColor(white: 1, alpha: 0.13), light: NSColor(white: 0, alpha: 0.13))
    private static let _muted = dynamic("sudoTextMuted", dark: NSColor(white: 1, alpha: 0.42), light: NSColor(white: 0, alpha: 0.40))
    private static let _hover = dynamic("sudoHover", dark: NSColor(white: 1, alpha: 0.06), light: NSColor(white: 0, alpha: 0.05))

    // MARK: helpers

    private static func rgb(_ r: Int, _ g: Int, _ b: Int) -> NSColor {
        NSColor(displayP3Red: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1)
    }

    private static func hex(_ v: Int) -> Color {
        Color(nsColor: rgb((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF))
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
    // The data palette — the only colours for graphs and calendar/schedule blocks (docs/DESIGN_SYSTEM.md).
    // Default theme: the ten brand colours below. Terminal: brighter "phosphor" versions of the same hues.
    static var blue: Color { pick(0x3478F6, 0x6FA8FF) }
    static var teal: Color { pick(0x00A6A6, 0x34D1C4) }
    static var green: Color { pick(0x34A853, 0x6FDC8C) }
    static var amber: Color { pick(0xF5B800, 0xFFB000) }
    static var orange: Color { pick(0xFF7A24, 0xFF8A3D) }
    static var red: Color { pick(0xF04452, 0xFF5A5F) }
    static var purple: Color { pick(0xA855F7, 0xC084FC) }
    static var pink: Color { pick(0xEC4899, 0xF472B6) }
    static var indigo: Color { pick(0x6366F1, 0x8B8FFF) }
    static var lime: Color { pick(0x84CC16, 0xA3E635) }

    /// In this order everywhere (series 1 is blue, 2 teal, …).
    static var palette: [Color] { [blue, teal, green, amber, orange, red, purple, pink, indigo, lime] }

    /// Colours given to calendar activities automatically. Reserved and left out: red (means "danger"),
    /// green (free time) and blue (sleep).
    static var activityPalette: [Color] { [teal, amber, orange, purple, pink, indigo, lime] }

    /// Sleep is always blue (Sleep Time, Sleep, Nap, Bedtime…; not "Time to prepare to sleep").
    static func isSleep(_ title: String) -> Bool {
        let t = title.lowercased().trimmingCharacters(in: .whitespaces)
        return t.hasPrefix("sleep") || t.hasPrefix("nap") || t.hasPrefix("bedtime") || t == "night sleep"
    }

    /// The palette colour for the n-th series of a chart (wraps around).
    static func series(_ n: Int) -> Color { palette[n % palette.count] }

    private static func pick(_ standard: Int, _ terminal: Int) -> Color {
        let v = AppStyle.isTerminal ? terminal : standard
        return Color(.displayP3, red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255,
                     blue: Double(v & 0xFF) / 255)
    }

    /// Stable across launches (unlike Swift's hashValue).
    static func forTitle(_ title: String) -> Color {
        if isSleep(title) { return blue }
        let key = title.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).joined(separator: " ")
        var h: UInt64 = 1469598103934665603
        for b in key.utf8 { h = (h ^ UInt64(b)) &* 1099511628211 }
        let colours = activityPalette
        return colours[Int(h % UInt64(colours.count))]
    }

    static func forCourse(_ id: Int?) -> Color { activityPalette[((id ?? 0) * 5) % activityPalette.count] }

    static func forCategory(_ c: String?) -> Color? {
        switch c?.lowercased() {
        case "study": orange
        case "workout": lime
        case "class": indigo
        case "personal": pink
        case "work": indigo
        default: nil
        }
    }

    static func of(_ item: ScheduleItem) -> Color {
        if item.isClass { return forCourse(item.courseId) }
        if !item.isGoogle, let c = forCategory(item.category) { return c }
        return forTitle(item.title)
    }
}
