import Foundation

/// The app's single source of truth for dates: your time zone, first day of the week and date order
/// from Settings → General. Every date calculation (`AppTime.calendar`) and every date label
/// (`AppTime.date`, `.time`, …) goes through here, so all screens agree with each other and with
/// the assistant and reminders (which use the same settings in the backend).
///
/// Why not just override the system time zone? Tested: macOS's newer `Date.formatted` ignores that
/// override while `Calendar.current` follows it, which would make screens disagree.
enum AppTime {
    enum Order: String, CaseIterable, Sendable { case mdy = "MDY", dmy = "DMY", ymd = "YMD" }

    // Written only on the main thread (when settings load or change); read everywhere.
    nonisolated(unsafe) private(set) static var calendar: Calendar = .current
    nonisolated(unsafe) private(set) static var order: Order = .mdy
    nonisolated(unsafe) private static var cache: [String: DateFormatter] = [:]

    static var timeZone: TimeZone { calendar.timeZone }

    @MainActor
    static func apply(timeZone id: String, weekStart: String, dateFormat: String) {
        var cal = Calendar(identifier: .gregorian)
        cal.locale = .current
        cal.timeZone = TimeZone(identifier: id) ?? .current
        cal.firstWeekday = weekStart == "sunday" ? 1 : 2
        cal.minimumDaysInFirstWeek = 1
        calendar = cal
        order = Order(rawValue: dateFormat) ?? .mdy
        cache = [:]
    }

    // MARK: Labels

    /// "Nov 27" · "27 Nov" · "2026-11-27" (with `year`: "Nov 27, 2026" · "27 Nov 2026"; with `weekday`: "Fri, Nov 27")
    static func date(_ d: Date, year: Bool = false, weekday: Bool = false) -> String {
        let pattern: String
        switch order {
        case .mdy: pattern = (weekday ? "EEE, " : "") + (year ? "MMM d, y" : "MMM d")
        case .dmy: pattern = (weekday ? "EEE " : "") + (year ? "d MMM y" : "d MMM")
        case .ymd: pattern = (weekday ? "EEE " : "") + "yyyy-MM-dd"
        }
        return formatter(pattern: pattern).string(from: d)
    }

    /// "Thursday, November 26, 2026" · "Thursday 26 November 2026" · "Thursday, 2026-11-26"
    static func longDate(_ d: Date, year: Bool = true) -> String {
        let pattern: String
        switch order {
        case .mdy: pattern = year ? "EEEE, MMMM d, y" : "EEEE, MMMM d"
        case .dmy: pattern = year ? "EEEE d MMMM y" : "EEEE d MMMM"
        case .ymd: pattern = "EEEE, yyyy-MM-dd"
        }
        return formatter(pattern: pattern).string(from: d)
    }

    /// "3:05 PM" or "15:05", following the Mac's 12/24-hour preference.
    static func time(_ d: Date) -> String {
        let key = "time"
        if let f = cache[key] { return f.string(from: d) }
        let f = DateFormatter()
        f.locale = .current
        f.calendar = calendar
        f.timeZone = timeZone
        f.dateStyle = .none
        f.timeStyle = .short
        cache[key] = f
        return f.string(from: d)
    }

    /// Any FormatStyle, pinned to the app's time zone and calendar (e.g. chart axis labels).
    static func style(_ s: Date.FormatStyle) -> Date.FormatStyle {
        var s = s
        s.timeZone = timeZone
        s.calendar = calendar
        return s
    }

    static func format(_ d: Date, _ s: Date.FormatStyle) -> String { d.formatted(style(s)) }

    /// Example shown next to each choice in Settings.
    static func example(_ o: Order) -> String {
        let sample = calendar.date(from: DateComponents(year: 2026, month: 11, day: 27)) ?? .now
        let saved = order
        order = o
        defer { order = saved }
        let label = date(sample, year: true)
        switch o {
        case .mdy: return "\(label) — month first"
        case .dmy: return "\(label) — day first"
        case .ymd: return "\(label) — year first"
        }
    }

    private static func formatter(pattern: String) -> DateFormatter {
        if let f = cache[pattern] { return f }
        let f = DateFormatter()
        f.locale = .current  // month and weekday names in your language
        f.calendar = calendar
        f.timeZone = timeZone
        f.dateFormat = pattern
        cache[pattern] = f
        return f
    }
}
