import AppKit
import SwiftUI

/// The app's visual theme (Settings → General → Appearance). Default is the standard proto_1 look; Terminal is an
/// amber-on-black retro terminal (monospaced type, dashed outlines, square corners, faint CRT scanlines); Orbit is
/// deep-space navy with glowing blue (soft glow on cards, rounded corners, a faint starfield and nebula); Terminal Blue
/// is the Terminal look in Orbit's colours.
enum AppStyle: String, CaseIterable, Identifiable, Sendable {
    case standard, terminal, orbit, terminalBlue
    var id: String { rawValue }
    var label: String {
        switch self {
        case .standard: "Default"
        case .terminal: "Terminal"
        case .orbit: "Orbit"
        case .terminalBlue: "Terminal Blue"
        }
    }

    /// Each theme = a look (shapes, type, overlay) + a colour set. Terminal Blue is the Terminal look in Orbit colours.
    enum Colors { case standard, amber, space }
    var colors: Colors {
        switch self {
        case .standard: .standard
        case .terminal: .amber
        case .orbit, .terminalBlue: .space
        }
    }

    static let key = "appTheme"
    /// Set at launch and whenever the setting changes (the root view re-renders everything on change).
    nonisolated(unsafe) static var current: AppStyle =
        AppStyle(rawValue: UserDefaults.standard.string(forKey: key) ?? "") ?? .standard
    /// Terminal look: monospaced type, dashed outlines, square corners, CRT scanlines.
    static var isTerminal: Bool { current == .terminal || current == .terminalBlue }
    /// Orbit look: rounded cards with a soft glow, starfield.
    static var isOrbit: Bool { current == .orbit }
    /// Themed looks are always dark; only Default follows the Mode setting.
    static var alwaysDark: Bool { current != .standard }
}

/// Colour tokens — the only colours screens should use (see docs/DESIGN_SYSTEM.md).
/// Default theme: dark first, with matching Light mode values. Terminal: amber phosphor. Orbit: space blue. Themes
/// other than Default are always dark.
/// Meanings are fixed in both: success = done/healthy, warning = needs attention, danger = overdue/failed/destructive,
/// info = neutral highlight. The accent is the macOS accent colour in Default and amber in Terminal.
enum Theme {
    /// The value for the active theme.
    private static func v(_ standard: Color, _ amber: Color, _ space: Color) -> Color {
        switch AppStyle.current.colors {
        case .standard: standard
        case .amber: amber
        case .space: space
        }
    }

    // MARK: Surfaces (back to front)

    /// Window and page background. #1E222A in dark mode; near-black in Terminal.
    static var background: Color { v(_background, hex(0x0E0B06), hex(0x070A12)) }
    /// Sidebar column, a step darker so the navigation reads as its own area.
    static var sidebar: Color { v(_sidebar, hex(0x0A0804), hex(0x05070D)) }
    /// Cards and panels: slightly lighter than the page.
    static var surface: Color { v(_surface, hex(0x14100A), hex(0x0D1424)) }
    /// Things inside a card (rows, chips, tiles, inputs).
    static var surfaceSecondary: Color { v(_surface2, hex(0x1D170E), hex(0x131C30)) }
    /// Popovers, menus and floating panels.
    static var elevated: Color { v(_elevated, hex(0x221B10), hex(0x182238)) }

    // MARK: Lines

    /// Card outlines and list separators.
    static var border: Color { v(_border, amber.opacity(0.42), glow.opacity(0.28)) }
    /// Dividing lines between page areas (toolbar, columns).
    static var line: Color { v(_line, amber.opacity(0.30), glow.opacity(0.20)) }

    // MARK: Text

    static var textPrimary: Color { v(.primary, amber, hex(0xD6E9FF)) }
    static var textSecondary: Color { v(.secondary, amber.opacity(0.72), hex(0x8FB3DB)) }
    /// Timestamps and hints: still at least 4.5:1 on cards in every theme and appearance.
    static var textMuted: Color { v(_muted, amber.opacity(0.62), hex(0x7593B8)) }

    // MARK: Meaning

    static var accent: Color { v(.accentColor, amber, glow) }
    /// Text and icons on an accent fill (selected sidebar item, primary buttons).
    static var onAccent: Color { v(.white, hex(0x0E0B06), hex(0x041022)) }
    /// Text on a warning fill (the Agent approvals badge): dark on orange in Dark mode, white on dark orange in Light.
    static var onWarning: Color { v(_onWarning, hex(0x0E0B06), hex(0x041022)) }
    /// Text on a danger fill (the unread-reminders count): dark on light red in Dark mode, white on dark red in Light
    /// (≥5.7:1 in every theme). Same values as `onWarning`, kept separate so each can change with its own fill.
    static var onDanger: Color { v(_onDanger, hex(0x0E0B06), hex(0x041022)) }
    // Meaning colours come from the data palette (one colour system): green, orange, red, blue. In Light mode
    // (Default theme) they are darker shades of the same hues, so they stay readable as text on white (≥4.5:1); in
    // Dark mode danger and info are lighter than the palette so they're readable as text on the dark cards (≥4.5:1).
    static var success: Color { v(_success, EventColor.green, EventColor.green) }
    static var warning: Color { v(_warning, EventColor.orange, EventColor.orange) }
    static var danger: Color { v(_danger, EventColor.red, EventColor.red) }
    static var info: Color { v(_info, EventColor.blue, EventColor.blue) }
    /// Content written by the AI (insights, suggestions, the AI status). Only for AI-made content.
    static var ai: Color { v(_ai, EventColor.purple, EventColor.purple) }

    // MARK: States

    /// Hover background for rows and plain buttons.
    static var hover: Color { v(_hover, amber.opacity(0.10), glow.opacity(0.10)) }
    /// Selected row / active segment background (accent-tinted).
    static var selected: Color { accent.opacity(0.16) }
    /// Opacity for disabled content.
    static let disabledOpacity: Double = 0.45

    /// The Terminal theme's phosphor amber.
    static let amber = Color(nsColor: NSColor(displayP3Red: 1.0, green: 0.69, blue: 0.16, alpha: 1))
    /// The Orbit theme's glowing blue.
    static let glow = Color(nsColor: NSColor(displayP3Red: 0.30, green: 0.72, blue: 1.0, alpha: 1))

    // MARK: Default theme values (dark / light)

    private static let _background = dynamic("sudoBackground", dark: rgb(0x1E, 0x22, 0x2A), light: .windowBackgroundColor)
    private static let _sidebar = dynamic("sudoSidebar", dark: rgb(0x1A, 0x1D, 0x24), light: NSColor(white: 0.94, alpha: 1))
    private static let _surface = dynamic("sudoSurface", dark: rgb(0x23, 0x28, 0x31), light: .white)
    private static let _surface2 = dynamic("sudoSurface2", dark: rgb(0x2A, 0x2F, 0x39), light: NSColor(white: 0.955, alpha: 1))
    private static let _elevated = dynamic("sudoElevated", dark: rgb(0x2E, 0x34, 0x3E), light: .white)
    private static let _border = dynamic("sudoBorder", dark: NSColor(white: 1, alpha: 0.09), light: NSColor(white: 0, alpha: 0.10))
    private static let _line = dynamic("sudoLine", dark: NSColor(white: 1, alpha: 0.13), light: NSColor(white: 0, alpha: 0.13))
    private static let _muted = dynamic("sudoTextMuted", dark: NSColor(white: 1, alpha: 0.54), light: NSColor(white: 0, alpha: 0.56))
    private static let _success = dynamic("sudoSuccess", dark: rgb(0x34, 0xA8, 0x53), light: rgb(0x1E, 0x7E, 0x34))
    private static let _warning = dynamic("sudoWarning", dark: rgb(0xFF, 0x7A, 0x24), light: rgb(0x9A, 0x3F, 0x00))
    private static let _onWarning = dynamic("sudoOnWarning", dark: rgb(0x1E, 0x22, 0x2A), light: .white)
    private static let _onDanger = dynamic("sudoOnDanger", dark: rgb(0x1E, 0x22, 0x2A), light: .white)
    private static let _danger = dynamic("sudoDanger", dark: rgb(0xFF, 0x6B, 0x76), light: rgb(0xC8, 0x10, 0x2E))
    private static let _info = dynamic("sudoInfo", dark: rgb(0x6F, 0xA8, 0xFF), light: rgb(0x1F, 0x5F, 0xCC))
    private static let _ai = dynamic("proto_1", dark: rgb(0xC0, 0x84, 0xFC), light: rgb(0x7E, 0x22, 0xCE))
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
    // (Default, Terminal, Orbit)
    static var blue: Color { pick(0x3478F6, 0x6FA8FF, 0x4DB8FF) }
    static var teal: Color { pick(0x00A6A6, 0x34D1C4, 0x2ED8D8) }
    static var green: Color { pick(0x34A853, 0x6FDC8C, 0x4ADE80) }
    static var amber: Color { pick(0xF5B800, 0xFFB000, 0xFACC15) }
    static var orange: Color { pick(0xFF7A24, 0xFF8A3D, 0xFB923C) }
    static var red: Color { pick(0xF04452, 0xFF5A5F, 0xF87171) }
    static var purple: Color { pick(0xA855F7, 0xC084FC, 0xB794F6) }
    static var pink: Color { pick(0xEC4899, 0xF472B6, 0xF472B6) }
    static var indigo: Color { pick(0x6366F1, 0x8B8FFF, 0x818CF8) }
    static var lime: Color { pick(0x84CC16, 0xA3E635, 0xA3E635) }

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

    /// Palette colours by name (To-Do projects store the name, so they follow the theme).
    static let names = ["blue", "teal", "green", "amber", "orange", "red", "purple", "pink", "indigo", "lime"]
    static func named(_ name: String?) -> Color {
        guard let name, let i = names.firstIndex(of: name) else { return blue }
        return palette[i]
    }

    /// The palette colour for the n-th series of a chart (wraps around).
    static func series(_ n: Int) -> Color { palette[n % palette.count] }

    private static func pick(_ standard: Int, _ terminal: Int, _ orbit: Int) -> Color {
        let v: Int
        switch AppStyle.current.colors {
        case .standard: v = standard
        case .amber: v = terminal
        case .space: v = orbit
        }
        return Color(.displayP3, red: Double((v >> 16) & 0xFF) / 255, green: Double((v >> 8) & 0xFF) / 255,
                     blue: Double(v & 0xFF) / 255)
    }

    /// Stable across launches (unlike Swift's hashValue).
    static func forTitle(_ title: String) -> Color {
        if isSleep(title) { return blue }
        let key = title.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).joined(separator: " ")
        let colours = activityPalette
        return colours[Int(key.stableHash % UInt64(colours.count))]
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

extension String {
    /// FNV-1a style hash: the same number on every launch (Swift's `hashValue` changes each run), for colours and saved keys.
    /// Don't change the numbers: event colours depend on them.
    var stableHash: UInt64 {
        var h: UInt64 = 1469598103934665603
        for b in utf8 { h = (h ^ UInt64(b)) &* 1099511628211 }
        return h
    }
}
