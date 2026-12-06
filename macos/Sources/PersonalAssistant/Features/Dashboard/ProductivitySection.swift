import Charts
import SwiftUI

/// The Dashboard's analytics (last 7 / 30 / 90 days): real focus time, tasks done vs. carried over, where the
/// calendar time went, and the next 7 days' workload. Only real numbers: days with no history are shown as
/// "no data", never as zero, and comparisons appear only when both periods are known. Nothing academic.
struct ProductivitySection: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openTasks: [TaskItem]
    var openSection: (SidebarItem) -> Void

    enum Range: String, CaseIterable, Identifiable {
        case week = "7 days", month = "30 days", quarter = "90 days"
        var id: String { rawValue }
        var days: Int { switch self { case .week: 7; case .month: 30; case .quarter: 90 } }
    }

    @AppStorage("dashboardRange") private var range: Range = .week
    @State private var data: Productivity?
    @State private var loadedDays: Int?   // which range `data` is for: charts never show another range's numbers
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: Layout.gap) {
            SectionHeader(title: "Your productivity", subtitle: subtitle) {
                PageTabs(selection: $range, tabs: Range.allCases, label: "Time range")
            }
            if loadedDays != range.days {
                Card {
                    if failed {
                        EmptyState(icon: "chart.bar.xaxis", title: "Couldn’t load your analytics",
                                   message: "Check that proto_1’s backend is running, then try again.",
                                   actionTitle: "Try Again") { Task { await load() } }
                    } else {
                        LoadingState()
                    }
                }
            } else {
                AdaptiveColumns(minColumnWidth: 340) { focusCard; tasksCard }
                timeCard
                AdaptiveColumns(weights: [3, 2], minColumnWidth: 300) { workloadCard; openTasksCard }
            }
        }
        .task(id: "\(range.days)-\(events.dataVersion)") { await load() }
    }

    private var subtitle: String? {
        guard let d = data, let since = DayString.date(d.trackingSince) else { return nil }
        let start = DayString.date(d.start) ?? .now
        return since > start ? "Timer and due-date history started \(AppTime.date(since)); earlier days show as no data." : nil
    }

    private func load() async {
        guard let api else { return }
        let days = range.days
        failed = false
        do {
            data = try await api.get("/dashboard/productivity", query: ["days": "\(days)"])
            loadedDays = days
        } catch is CancellationError {
        } catch { failed = true }
    }

    // MARK: Focus

    private var focusCard: some View {
        Card(title: "Focus time", icon: "timer", fillHeight: true) {
            if let d = data {
                let tracked = d.focus.filter(\.tracked)
                if tracked.allSatisfy({ $0.totalSeconds == 0 }) {
                    CardEmpty(icon: "timer", text: "Start a task or habit timer: the time you record shows up here.")
                } else {
                    Text(focusSummary(d)).font(.captionText).foregroundStyle(.secondary)
                    Chart {
                        ForEach(tracked, id: \.day) { f in
                            let x = DayString.date(f.day) ?? .now
                            BarMark(x: .value("Day", x, unit: .day), y: .value("Hours", Double(f.taskSeconds) / 3600))
                                .foregroundStyle(by: .value("Kind", "Tasks"))
                            BarMark(x: .value("Day", x, unit: .day), y: .value("Hours", Double(f.habitSeconds) / 3600))
                                .foregroundStyle(by: .value("Kind", "Habits"))
                        }
                    }
                    .chartForegroundStyleScale(["Tasks": EventColor.blue, "Habits": EventColor.green])
                    .chartXScale(domain: xDomain(d))
                    .chartXAxis { dayAxis(d.days) }
                    .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { v in
                        AxisGridLine(); AxisValueLabel("\(v.as(Double.self).map { $0 < 1 ? String(format: "%.1f", $0) : "\(Int($0))" } ?? "")h")
                    } }
                    .chartLegend(position: .bottom, alignment: .leading)
                    .frame(height: 150)
                }
            } else { LoadingState() }
        }
    }

    private func focusSummary(_ d: Productivity) -> String {
        var s = "\(hours(d.focusTotalSeconds / 60)) recorded with timers"
        if d.focusTrackedDays < d.days { s += " · \(d.focusTrackedDays) of \(d.days) days have data" }
        if let prev = d.focusPreviousSeconds {
            s += " · " + (prev == d.focusTotalSeconds ? "same as" : d.focusTotalSeconds > prev ? "up from" : "down from")
                + " \(hours(prev / 60)) the \(d.days) days before"
        }
        return s
    }

    // MARK: Tasks

    private var tasksCard: some View {
        Card(title: "Tasks", icon: "checkmark.circle", fillHeight: true, actionTitle: "To-Do List", action: { openSection(.tasks) }) {
            if let d = data {
                if d.tasksCompleted == 0 && d.tasksCreated == 0 && d.tasksDue == 0 {
                    CardEmpty(icon: "checkmark.circle", text: "No tasks done or added in the last \(d.days) days.")
                } else {
                    Text(tasksSummary(d)).font(.captionText).foregroundStyle(.secondary)
                    Chart {
                        ForEach(d.tasks, id: \.day) { t in
                            let x = DayString.date(t.day) ?? .now
                            BarMark(x: .value("Day", x, unit: .day), y: .value("Tasks", t.completed))
                                .foregroundStyle(by: .value("Series", "Done"))
                                .position(by: .value("Series", "Done"))
                            if let c = t.carriedOver {
                                BarMark(x: .value("Day", x, unit: .day), y: .value("Tasks", c))
                                    .foregroundStyle(by: .value("Series", "Carried over"))
                                    .position(by: .value("Series", "Carried over"))
                            }
                        }
                    }
                    .chartForegroundStyleScale(["Done": EventColor.teal, "Carried over": EventColor.orange])
                    .chartXScale(domain: xDomain(d))
                    .chartXAxis { dayAxis(d.days) }
                    .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { v in
                        AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)")
                    } }
                    .chartLegend(position: .bottom, alignment: .leading)
                    .frame(height: 150)
                }
            } else { LoadingState() }
        }
    }

    private func tasksSummary(_ d: Productivity) -> String {
        var parts = ["\(d.tasksCompleted) done (\(d.tasksCompletedPrevious) the \(d.days) days before)", "\(d.tasksCreated) added"]
        if let rate = d.onTimeRate {
            parts.append("\(Int((rate * 100).rounded()))% of \(d.tasksDue) due were done on time")
        }
        return parts.joined(separator: " · ")
    }

    // MARK: Where the time goes

    private var timeCard: some View {
        Card(title: "Where your time goes", icon: "chart.pie") {
            if let t = data?.time {
                let shown = t.slices.filter { $0.minutes > 0 }
                let colors = timeSliceColors(shown)
                Text("Your calendar over the last \(data?.days ?? 7) days: \(hours(t.busyMinutes)) scheduled · \(hours(t.freeMinutes)) free. All-day and “free” events aren’t counted.")
                    .font(.captionText).foregroundStyle(.secondary)
                HStack(alignment: .top, spacing: Space.xl) {
                    DonutChart(slices: shown.map { .init(label: $0.label, value: Double($0.minutes), color: colors[$0.label] ?? Theme.textMuted) },
                               center: hours(t.freeMinutes / max(1, data?.days ?? 1)), centerLabel: "free a day",
                               format: { hours(Int($0)) }, showLegend: false)
                        .frame(width: 140)
                    VStack(alignment: .leading, spacing: Space.sm) {
                        ForEach(shown, id: \.label) { sl in
                            let share = Double(sl.minutes) / Double(max(1, t.totalMinutes))
                            HStack(spacing: Space.sm) {
                                Circle().fill(colors[sl.label] ?? Theme.textMuted).frame(width: 8, height: 8)
                                Text(sl.label).font(.secondaryText).lineLimit(1).frame(minWidth: 120, maxWidth: 200, alignment: .leading)
                                ProgressBar(value: share, tint: colors[sl.label] ?? Theme.textMuted)
                                Text(hours(sl.minutes)).font(.secondaryText.monospacedDigit()).frame(width: 70, alignment: .trailing)
                                Text("\(Int((share * 100).rounded()))%").font(.captionText.monospacedDigit())
                                    .foregroundStyle(.secondary).frame(width: 34, alignment: .trailing)
                            }
                            .help("\(sl.label): \(hours(sl.minutes)), about \(hours(sl.minutes / max(1, data?.days ?? 1))) a day")
                        }
                    }
                    .frame(maxWidth: .infinity)
                }
            } else { LoadingState() }
        }
    }

    // MARK: Next 7 days

    private var workloadCard: some View {
        Card(title: "Next 7 days", icon: "calendar.badge.clock", fillHeight: true, actionTitle: "Calendar", action: { openSection(.schedule) }) {
            if let w = data?.workload {
                let busiest = w.max { $0.busyMinutes < $1.busyMinutes }
                if let b = busiest, b.busyMinutes > 0, let date = DayString.date(b.day) {
                    Text("Busiest: \(AppTime.date(date, weekday: true)), \(hours(b.busyMinutes)) scheduled"
                         + (b.tasksDue > 0 ? ", \(b.tasksDue) task\(b.tasksDue == 1 ? "" : "s") due" : ""))
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Chart(w, id: \.day) { d in
                    let x = DayString.date(d.day) ?? .now
                    BarMark(x: .value("Day", x, unit: .day), y: .value("Hours", Double(d.busyMinutes) / 60))
                        .foregroundStyle(by: .value("Series", "Scheduled"))
                        .cornerRadius(Radius.xs)
                        .annotation(position: .top) {
                            if d.tasksDue > 0 {
                                Label("\(d.tasksDue)", systemImage: "checklist").font(.smallText).foregroundStyle(.secondary)
                                    .labelStyle(.titleAndIcon)
                            }
                        }
                }
                .chartForegroundStyleScale(["Scheduled": EventColor.indigo])
                .chartLegend(.hidden)
                .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.abbreviated))) } }
                .chartYAxis { AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) { v in
                    AxisGridLine(); AxisValueLabel("\(v.as(Int.self) ?? 0)h")
                } }
                .frame(height: 140)
                Text("Bars: scheduled hours (classes count as Busy). The number on top: tasks due that day.")
                    .font(.captionText).foregroundStyle(.secondary)
            } else { LoadingState() }
        }
    }

    private var openTasksCard: some View {
        Card(title: "Open tasks", icon: "tray.full", fillHeight: true, actionTitle: "To-Do List", action: { openSection(.tasks) }) {
            if openTasks.isEmpty {
                CardEmpty(icon: "tray", text: "No open tasks.")
            } else {
                let order: [(Priority, String, Color)] = [(.urgent, "Urgent", Theme.danger), (.high, "High", Theme.warning),
                                                          (.medium, "Medium", Theme.info), (.low, "Low", Theme.textMuted)]
                let slices = order.compactMap { p, name, color -> DonutChart.Slice? in
                    let n = openTasks.filter { $0.priority == p }.count
                    return n == 0 ? nil : DonutChart.Slice(label: name, value: Double(n), color: color)
                }
                DonutChart(slices: slices, center: "\(openTasks.count)", centerLabel: "open")
                let withDate = openTasks.filter { $0.dueAt != nil }.count
                Text("\(withDate) with a due date · \(openTasks.count - withDate) without")
                    .font(.captionText).foregroundStyle(.secondary)
            }
        }
    }

    // MARK: Helpers

    private func xDomain(_ d: Productivity) -> ClosedRange<Date> {
        let a = DayString.date(d.start) ?? .now
        let b = AppTime.calendar.date(byAdding: .day, value: 1, to: DayString.date(d.end) ?? .now) ?? .now
        return a...b
    }

    @AxisContentBuilder
    private func dayAxis(_ days: Int) -> some AxisContent {
        if days <= 7 {
            AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: AppTime.style(.dateTime.weekday(.narrow))) }
        } else {
            AxisMarks(values: .stride(by: .day, count: days <= 30 ? 7 : 21)) { _ in
                AxisGridLine(); AxisValueLabel(format: AppTime.style(.dateTime.month(.abbreviated).day()))
            }
        }
    }

    private func hours(_ minutes: Int) -> String {
        if minutes < 60 { return "\(minutes)m" }
        let h = minutes / 60, m = minutes % 60
        return m == 0 ? "\(h)h" : "\(h)h \(m)m"
    }
}

/// One colour per calendar activity, the same in the ring and the list (and as in the calendar).
func timeSliceColors(_ slices: [TimeSlice]) -> [String: Color] {
    var out: [String: Color] = [:]
    for sl in slices {
        switch sl.kind {
        case "free": out[sl.label] = EventColor.green.opacity(0.75)
        case "other": out[sl.label] = Theme.textMuted
        case "busy": out[sl.label] = Theme.textMuted.opacity(0.6)  // classes and other private commitments
        default: out[sl.label] = EventColor.forTitle(sl.label)
        }
    }
    return out
}
