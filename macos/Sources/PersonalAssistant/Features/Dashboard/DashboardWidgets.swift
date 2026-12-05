import Charts
import SwiftUI

// Building blocks for the dashboard: stat tiles, the day timeline and the charts.

/// Today from midnight to midnight: busy blocks in their calendar colour, free time in green, a line for now.
struct DayTimeline: View {
    let items: [ScheduleItem]
    let free: [FreeSlot]
    let day: Date

    private var start: Date { AppTime.calendar.startOfDay(for: day) }
    private var end: Date { AppTime.calendar.date(byAdding: .day, value: 1, to: start)! }

    var body: some View {
        VStack(spacing: Space.xs) {
            GeometryReader { geo in
                let w = geo.size.width
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: Radius.sm).fill(Color.secondary.opacity(0.12))
                    ForEach(Array(free.enumerated()), id: \.offset) { _, f in
                        if let a = f.start, let b = f.end {
                            segment(a, b, w).fill(Theme.success.opacity(0.28))
                        }
                    }
                    ForEach(items.filter { $0.allDay != true }) { item in
                        segment(item.startAt, item.endAt, w)
                            .fill(color(item).opacity(item.endAt < .now ? 0.45 : 0.9))
                            .help("\(item.title) · \(AppTime.time(item.startAt))–\(AppTime.time(item.endAt))")
                    }
                    if .now > start && .now < end {
                        Rectangle().fill(Theme.danger).frame(width: 2, height: geo.size.height + 6)
                            .offset(x: x(.now, w) - 1, y: 0)
                    }
                }
            }
            .frame(height: 22)
            HStack {
                ForEach([0, 6, 12, 18, 24], id: \.self) { h in
                    Text(label(h)).font(.caption2).foregroundStyle(.secondary)
                    if h != 24 { Spacer() }
                }
            }
        }
    }

    private func x(_ d: Date, _ w: CGFloat) -> CGFloat {
        let f = d.timeIntervalSince(start) / end.timeIntervalSince(start)
        return CGFloat(min(1, max(0, f))) * w
    }

    private func segment(_ a: Date, _ b: Date, _ w: CGFloat) -> some Shape {
        let x0 = x(a, w), x1 = x(b, w)
        return RoundedRectangle(cornerRadius: 4).path(in: CGRect(x: x0, y: 0, width: max(2, x1 - x0), height: 22))
    }

    private func color(_ item: ScheduleItem) -> Color {
        EventColor.of(item)
    }

    private func label(_ h: Int) -> String {
        let d = AppTime.calendar.date(byAdding: .hour, value: h, to: start)!
        return AppTime.time(d)
    }
}

/// Busy hours per day this week; today in the accent colour.
struct WeekBusyChart: View {
    let days: [DayStat]

    var body: some View {
        Chart(days, id: \.day) { d in
            let date = DayString.date(d.day) ?? .now
            BarMark(x: .value("Day", date, unit: .day), y: .value("Hours", Double(d.scheduledMinutes) / 60))
                .foregroundStyle(AppTime.calendar.isDateInToday(date) ? EventColor.blue : EventColor.blue.opacity(0.4))
                .cornerRadius(4)
        }
        .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.narrow))) } }
        .chartYAxis { AxisMarks(position: .leading) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)h") } }
    }
}

/// Tasks completed per day this week.
struct WeekTasksChart: View {
    let days: [DayStat]

    var body: some View {
        Chart(days, id: \.day) { d in
            let date = DayString.date(d.day) ?? .now
            BarMark(x: .value("Day", date, unit: .day), y: .value("Done", d.tasksCompleted))
                .foregroundStyle(EventColor.teal.gradient)
                .cornerRadius(4)
        }
        .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.narrow))) } }
        .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { v in AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)") } }
        .chartYScale(domain: 0...max(3, days.map(\.tasksCompleted).max() ?? 0))
    }
}

/// A ring chart with a legend and a number in the middle.
struct DonutChart: View {
    struct Slice: Identifiable { let label: String; let value: Double; let color: Color; var id: String { label } }
    let slices: [Slice]
    let center: String
    let centerLabel: String
    var format: (Double) -> String = { "\(Int($0))" }
    var showLegend = true

    var body: some View {
        HStack(spacing: 14) {
            ZStack {
                Chart(slices) { s in
                    SectorMark(angle: .value("Value", s.value), innerRadius: .ratio(0.62), angularInset: 1.5)
                        .foregroundStyle(s.color)
                        .cornerRadius(3)
                }
                .chartLegend(.hidden)
                VStack(spacing: 0) {
                    Text(center).font(.title3.weight(.semibold)).monospacedDigit()
                    Text(centerLabel).font(.caption2).foregroundStyle(.secondary)
                }
            }
            .frame(width: 112, height: 112)
            if showLegend { legend }
        }
    }

    private var legend: some View {
        Group {
            VStack(alignment: .leading, spacing: 5) {
                ForEach(slices) { s in
                    HStack(spacing: 6) {
                        Circle().fill(s.color).frame(width: 8, height: 8)
                        Text(s.label).font(.caption).lineLimit(1)
                        Spacer(minLength: 4)
                        Text(format(s.value)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }
}

/// The last five weeks of daily habits: one row per week (this week on top), one column per weekday.
/// Darker green = more habits done that day.
struct HabitHeatmap: View {
    let days: [DayCompletion]  // oldest first
    var weeks = 5
    var cell: CGFloat = 20       // square size; smaller for compact cards
    var showLegend = true

    var body: some View {
        let cal = AppTime.calendar
        let today = cal.startOfDay(for: .now)
        let thisWeek = cal.dateInterval(of: .weekOfYear, for: today)?.start ?? today
        let byDay = Dictionary(days.map { ($0.day, $0) }, uniquingKeysWith: { a, _ in a })
        let names = (0..<7).map { i in
            AppTime.style(.dateTime.weekday(.narrow)).format(cal.date(byAdding: .day, value: i, to: thisWeek)!)
        }
        let gap = max(3, cell / 4)
        VStack(alignment: .center, spacing: gap) {
            HStack(spacing: gap) {
                Text("").frame(width: 44)
                ForEach(0..<7, id: \.self) { i in
                    Text(names[i]).font(.caption2).foregroundStyle(.secondary).frame(width: cell)
                }
            }
            ForEach(0..<weeks, id: \.self) { w in
                let start = cal.date(byAdding: .weekOfYear, value: -w, to: thisWeek)!
                HStack(spacing: gap) {
                    Text(w == 0 ? "This wk" : AppTime.style(.dateTime.month(.abbreviated).day()).format(start))
                        .font(.caption2).foregroundStyle(.secondary).frame(width: 44, alignment: .trailing)
                    ForEach(0..<7, id: \.self) { d in
                        let day = cal.date(byAdding: .day, value: d, to: start)!
                        let c = byDay[DayString.from(day)]
                        RoundedRectangle(cornerRadius: 3)
                            .fill(day > today ? Color.clear : fill(c))
                            .overlay(cal.isDateInToday(day) ? RoundedRectangle(cornerRadius: 3).strokeBorder(.primary.opacity(0.6)) : nil)
                            .frame(width: cell, height: cell)
                            .help(day > today ? "" : "\(AppTime.date(day, year: false, weekday: true)): \(c?.completed ?? 0) of \(c?.total ?? 0) habits")
                    }
                }
            }
            if showLegend { HStack(spacing: Space.xs) {
                Text("Less").font(.caption2).foregroundStyle(.secondary)
                ForEach([0.0, 0.34, 0.67, 1.0], id: \.self) { v in
                    RoundedRectangle(cornerRadius: 2).fill(v == 0 ? Color.secondary.opacity(0.15) : Theme.success.opacity(0.25 + v * 0.75))
                        .frame(width: 10, height: 10)
                }
                Text("More").font(.caption2).foregroundStyle(.secondary)
            }
            .padding(.top, 2) }
        }
        .frame(maxWidth: .infinity)
    }

    private func fill(_ d: DayCompletion?) -> Color {
        guard let d, d.total > 0, d.completed > 0 else { return Color.secondary.opacity(0.15) }
        return Theme.success.opacity(0.25 + 0.75 * Double(d.completed) / Double(d.total))
    }
}

/// Current grade per course as horizontal bars (0–100%).
struct GradesChart: View {
    struct Row: Identifiable { let course: String; let percent: Double; let letter: String?; var id: String { course } }
    let rows: [Row]

    var body: some View {
        Chart(rows) { r in
            BarMark(x: .value("Percent", r.percent), y: .value("Course", r.course))
                .foregroundStyle(color(r.percent).gradient)
                .cornerRadius(4)
                .annotation(position: .trailing) {
                    Text((r.letter.map { "\($0) · " } ?? "") + String(format: "%.0f%%", r.percent))
                        .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
        }
        .chartXScale(domain: 0...115)
        .chartXAxis(.hidden)
        .chartYAxis { AxisMarks { _ in AxisValueLabel().font(.caption) } }
        .frame(height: CGFloat(max(1, rows.count)) * 34)
    }

    private func color(_ p: Double) -> Color {
        p >= 90 ? Theme.success : p >= 80 ? EventColor.teal : p >= 70 ? Theme.warning : Theme.danger
    }

    /// Short course names: "FIN 2800-04 Financial Decision Making | Autumn 2026 | CRN 2594" → "FIN 2800-04 Financial Decision Making".
    static func shortName(_ s: String) -> String {
        let first = s.split(separator: "|").first.map { $0.trimmingCharacters(in: .whitespaces) } ?? s
        return first.count > 34 ? String(first.prefix(32)) + "…" : first
    }
}


extension FreeSlot {
    var start: Date? { try? Date(startAt, strategy: .iso8601) }
    var end: Date? { try? Date(endAt, strategy: .iso8601) }
}
