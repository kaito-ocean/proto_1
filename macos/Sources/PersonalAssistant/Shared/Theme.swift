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
    static var success: Color { t ? hex(0xD7E36B) : _success }   // phosphor yellow-green
    static var warning: Color { t ? hex(0xFF8F1F) : _warning }   // hot orange
    static var danger: Color { t ? hex(0xFF5135) : _danger }     // red-orange
    static var info: Color { t ? hex(0xFFD58A) : _info }         // pale amber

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
    private static let _success = dynamic("sudoSuccess", dark: rgb(0x4C, 0xC3, 0x6A), light: rgb(0x2E, 0x9E, 0x4F))
    private static let _warning = dynamic("sudoWarning", dark: rgb(0xF2, 0xA1, 0x3B), light: rgb(0xC7, 0x77, 0x0E))
    private static let _danger = dynamic("sudoDanger", dark: rgb(0xF0, 0x5D, 0x5D), light: rgb(0xD0, 0x3A, 0x3A))
    private static let _info = dynamic("sudoInfo", dark: rgb(0x5A, 0xB4, 0xF0), light: rgb(0x1F, 0x7F, 0xC4))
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
    static var palette: [Color] { AppStyle.isTerminal ? terminalPalette : standardPalette }

    /// Warm phosphor shades for the Terminal theme (still distinct from each other).
    static let terminalPalette: [Color] = [
        Color(red: 1.00, green: 0.69, blue: 0.16),   // amber
        Color(red: 1.00, green: 0.50, blue: 0.20),   // orange
        Color(red: 0.95, green: 0.86, blue: 0.45),   // pale yellow
        Color(red: 0.86, green: 0.40, blue: 0.24),   // rust
        Color(red: 0.84, green: 0.89, blue: 0.42),   // yellow-green
        Color(red: 1.00, green: 0.80, blue: 0.60),   // peach
        Color(red: 0.75, green: 0.55, blue: 0.30),   // bronze
        Color(red: 1.00, green: 0.38, blue: 0.30),   // red-orange
        Color(red: 0.92, green: 0.72, blue: 0.40),   // sand
        Color(red: 0.70, green: 0.80, blue: 0.40),   // olive
        Color(red: 1.00, green: 0.60, blue: 0.45),   // coral
        Color(red: 0.62, green: 0.48, blue: 0.26),   // brown
    ]

    static let standardPalette: [Color] = [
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
