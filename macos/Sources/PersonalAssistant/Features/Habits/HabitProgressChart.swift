import Charts
import SwiftUI

/// Every habit on one graph (like Grade progression): each line is a habit's progress as a share of its daily
/// target, so habits with different units (times, pages, minutes) compare on one 0–100% scale.
/// Habits without an amount count 100% on days they're checked off.
struct HabitProgressChart: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let habits: [Habit]

    enum Period: Int, CaseIterable, Identifiable {
        case month = 30, quarter = 90, year = 365
        var id: Int { rawValue }
        var label: String { self == .month ? "Last 30 days" : self == .quarter ? "Last 90 days" : "Last 12 months" }
    }
    enum Mode: String, CaseIterable, Identifiable {
        case average = "7-day average", daily = "Each day"
        var id: String { rawValue }
    }

    @AppStorage("habitChartPeriod") private var period: Period = .month
    @AppStorage("habitChartMode") private var mode: Mode = .average
    @State private var filter: Int?
    @State private var logs: [Int: [String: HabitLog]] = [:]   // habit id → day → log
    @State private var loaded = false
    @State private var error: String?

    struct Point: Identifiable {
        let habit: String
        let date: Date
        let percent: Double
        var id: String { "\(habit)|\(date.timeIntervalSince1970)" }
    }

    private var shown: [Habit] { habits.filter { filter == nil || $0.id == filter } }

    var body: some View {
        Card(title: "Progress", icon: "chart.line.uptrend.xyaxis") {
            // One row when the card is wide enough, stacked in a narrow window (no horizontal overflow).
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.md) { pickers; Spacer(minLength: 0) }
                VStack(alignment: .leading, spacing: Space.sm) { pickers }
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await load() } })
            }
            let points = series()
            if !loaded {
                LoadingState()
            } else if points.allSatisfy({ $0.percent == 0 }) {
                // After a failed load the banner above explains; don't also claim nothing was logged.
                if error == nil { EmptyState(icon: "chart.line.uptrend.xyaxis", title: "No progress logged in this period",
                           message: "Check off habits or record timer sessions; the graph fills in day by day.") }
            } else {
                Chart {
                    ForEach(points) { p in
                        LineMark(x: .value("Date", p.date, unit: .day), y: .value("Progress", p.percent))
                            .foregroundStyle(by: .value("Habit", p.habit))
                            .interpolationMethod(.monotone)
                        if shown.count == 1 && mode == .average {
                            PointMark(x: .value("Date", p.date, unit: .day), y: .value("Day", dayPercent(p)))
                                .foregroundStyle(seriesColor(p.habit).opacity(0.5))
                                .symbolSize(24)
                        }
                    }
                }
                .chartForegroundStyleScale(domain: habits.map(\.name), range: habits.indices.map { EventColor.series($0) })
                .chartYScale(domain: 0...top(points))
                .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 5)) { v in
                    AxisGridLine(); AxisValueLabel("\(Int((v.as(Double.self) ?? 0).rounded()))%") } }
                .chartLegend(position: .bottom, alignment: .leading)
                .frame(height: 240)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Habit progress, \(period.label.lowercased())")
                .accessibilityValue(summary(points))
                Text(caption).font(.captionText).foregroundStyle(.secondary)
            }
        }
        .task(id: "\(period.rawValue)|\(habits.map(\.id))|\(events.dataVersion)") { await load() }
    }

    private var pickers: some View {
        Group {
            Picker("Period", selection: $period) { ForEach(Period.allCases) { Text($0.label).tag($0) } }.fixedSize()
            Picker("Habit", selection: $filter) {
                Text("All habits").tag(Int?.none)
                ForEach(habits) { Text($0.name).tag(Optional($0.id)) }
            }
            .fixedSize()
            Picker("Show", selection: $mode) { ForEach(Mode.allCases) { Text($0.rawValue).tag($0) } }.fixedSize()
        }
    }

    /// The habit's colour in the chart (the same order as `chartForegroundStyleScale`).
    private func seriesColor(_ name: String) -> Color {
        EventColor.series(habits.firstIndex { $0.name == name } ?? 0)
    }

    /// What the graph shows, in words, for VoiceOver: each habit's latest value and its best.
    private func summary(_ points: [Point]) -> String {
        Dictionary(grouping: points, by: \.habit).sorted { $0.key < $1.key }.map { name, ps in
            let sorted = ps.sorted { $0.date < $1.date }
            return "\(name): \(Int((sorted.last?.percent ?? 0).rounded()))% now, best \(Int((ps.map(\.percent).max() ?? 0).rounded()))%"
        }
        .joined(separator: "; ")
    }

    /// The scale zooms to the data (like the grade graph): small shares of a big target stay readable.
    private func top(_ points: [Point]) -> Double {
        let m = max(points.map(\.percent).max() ?? 0, shown.count == 1 && mode == .average
                    ? days.map { d in shown.map { share($0, d) }.max() ?? 0 }.max() ?? 0 : 0)
        if m >= 60 { return 100 }
        return min(100, max(5, (m * 1.25 / 5).rounded(.up) * 5))
    }

    private var caption: String {
        (mode == .average ? "Each line is a habit’s 7-day average share of its target. " : "Each point is one day's share of the target. ")
            + (shown.count == 1 && mode == .average ? "Dots: each day. " : "")
            + "100% = target reached (or checked off, for habits without an amount)."
    }

    // MARK: Data

    private var days: [Date] {
        let cal = AppTime.calendar
        let today = cal.startOfDay(for: .now)
        return (0..<period.rawValue).reversed().compactMap { cal.date(byAdding: .day, value: -$0, to: today) }
    }

    /// One day's share of the daily target (0–100).
    private func share(_ h: Habit, _ day: Date) -> Double {
        guard let log = logs[h.id]?[DayString.from(day)] else { return 0 }
        guard let target = h.targetValue, target > 0 else { return log.done ? 100 : 0 }
        let value = log.value ?? (log.done ? target : 0)
        return min(100, value / target * 100)
    }

    private func series() -> [Point] {
        let ds = days
        var out: [Point] = []
        for h in shown {
            let daily = ds.map { share(h, $0) }
            for (i, d) in ds.enumerated() {
                let v: Double
                if mode == .daily {
                    v = daily[i]
                } else {
                    let window = daily[max(0, i - 6)...i]
                    v = window.reduce(0, +) / Double(window.count)
                }
                out.append(Point(habit: h.name, date: d, percent: (v * 10).rounded() / 10))
            }
        }
        return out
    }

    private func dayPercent(_ p: Point) -> Double {
        guard let h = habits.first(where: { $0.name == p.habit }) else { return 0 }
        return share(h, p.date)
    }

    private func load() async {
        guard let api, let start = days.first else { return }
        var result: [Int: [String: HabitLog]] = [:]
        do {
            for h in habits {
                let list: [HabitLog] = try await api.get("/habits/\(h.id)/logs", query: ["start": DayString.from(start)])
                result[h.id] = Dictionary(list.map { ($0.day, $0) }, uniquingKeysWith: { a, _ in a })
            }
            logs = result
            error = nil
        } catch is CancellationError {
            return
        } catch { self.error = "Couldn’t load habit progress. Try again in a moment. (\(error.localizedDescription))" }
        loaded = true
        if let f = filter, !habits.contains(where: { $0.id == f }) { filter = nil }
    }
}
