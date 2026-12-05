import Charts
import SwiftUI

struct WeekOverview: Codable, Sendable {
    struct Day: Codable, Sendable, Identifiable {
        struct Longest: Codable, Sendable { var start: String; var end: String; var minutes: Int }
        var weekday: String
        var date: String
        var events: Int
        var busyMinutes: Int
        var freeMinutes: Int
        var longestFree: Longest?
        var conflicts: [String]
        var bigFreeBlocks: [String]
        var id: String { date }
    }
    struct CalendarPart: Codable, Sendable {
        var days: [Day]
        var busiestDay: String
        var lightestDay: String
        var totalBusyHours: Double
        var totalFreeHours: Double
        var conflicts: Int
    }
    struct Due: Codable, Sendable, Hashable { var title: String; var due: String; var priority: String? ; var course: String?; var type: String? }
    struct Workload: Codable, Sendable { var estimatedWorkHours: Double; var freeHours: Double; var fits: Bool; var note: String }
    struct Suggestion: Codable, Sendable, Hashable, Identifiable {
        var `for`: String
        var type: String
        var minutes: Int
        var due: String
        var suggestedSlot: String?
        var slotStart: Date?
        var note: String?
        var id: String { self.for + due }
    }
    var week: String
    var calendar: CalendarPart
    var tasksDue: [Due]
    var overdueTasks: [String]
    var deadlines: [Due]
    var workload: Workload
    var suggestions: [Suggestion]
}

/// Calendar → Week overview: load per day, what's due, and checked suggestions (nothing is auto-scheduled).
struct WeekOverviewSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let start: Date
    var onAdd: (WeekOverview.Suggestion) -> Void
    @State private var data: WeekOverview?
    @State private var error: String?

    var body: some View {
        Form {
            if let d = data {
                Section {
                    LabeledContent("Scheduled", value: String(format: "%.1f h", d.calendar.totalBusyHours))
                    LabeledContent("Free (working hours)", value: String(format: "%.1f h", d.calendar.totalFreeHours))
                    LabeledContent("Busiest day", value: d.calendar.busiestDay)
                    LabeledContent("Most free time", value: d.calendar.lightestDay)
                    if d.calendar.conflicts > 0 {
                        Label("^[\(d.calendar.conflicts) overlapping event](inflect: true)", systemImage: "exclamationmark.triangle")
                            .foregroundStyle(Theme.warning)
                    }
                    Chart(d.calendar.days) { day in
                        BarMark(x: .value("Day", String(day.weekday.prefix(3))), y: .value("Hours", Double(day.busyMinutes) / 60))
                            .foregroundStyle(by: .value("Kind", "Busy"))
                        BarMark(x: .value("Day", String(day.weekday.prefix(3))), y: .value("Hours", Double(day.freeMinutes) / 60))
                            .foregroundStyle(by: .value("Kind", "Free"))
                    }
                    .chartForegroundStyleScale(["Busy": EventColor.indigo, "Free": EventColor.green])  // data palette; green = free time
                    .frame(height: 140)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("Busy and free hours per day")
                    .accessibilityValue(d.calendar.days.map {
                        "\($0.weekday): \(DurationText.text(seconds: $0.busyMinutes * 60)) busy, \(DurationText.text(seconds: $0.freeMinutes * 60)) free"
                    }.joined(separator: "; "))
                } header: { Text(d.week) }

                Section("Workload") {
                    Label(d.workload.note, systemImage: d.workload.fits ? "checkmark.circle" : "exclamationmark.circle")
                        .foregroundStyle(d.workload.fits ? Theme.success : Theme.warning)
                    LabeledContent("Estimated work", value: String(format: "%.1f h", d.workload.estimatedWorkHours))
                }

                if !d.deadlines.isEmpty || !d.tasksDue.isEmpty || !d.overdueTasks.isEmpty {
                    Section("Due") {
                        ForEach(d.deadlines, id: \.self) { x in LabeledContent("\(x.title)\(x.course.map { " · \($0)" } ?? "")", value: x.due) }
                        ForEach(d.tasksDue, id: \.self) { x in LabeledContent(x.title, value: x.due) }
                        ForEach(d.overdueTasks, id: \.self) { t in LabeledContent(t, value: "Overdue").foregroundStyle(Theme.danger) }
                    }
                }

                Section {
                    if d.suggestions.isEmpty { Text("Nothing due needs time blocked this week.").foregroundStyle(.secondary) }
                    ForEach(d.suggestions) { s in
                        HStack {
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Text(s.for)
                                Text(s.suggestedSlot.map { "\($0) · due \(s.due)" } ?? (s.note ?? "")).font(.captionText).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if s.slotStart != nil {
                                Button("Add…") { onAdd(s); dismiss() }.accessibilityLabel("Add time for \(s.for)")
                            }
                        }
                    }
                } header: { Text("Suggested time") } footer: {
                    Text("Checked against your calendar and preferred hours. Add only what you want; free time is left free.")
                        .font(.captionText).foregroundStyle(.secondary)
                }
            } else if let error {
                ErrorBanner(message: error, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Looking at your week…")
            }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide, height: 640)
        .sheetTitle("Week Overview")
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        .task { await load() }
    }

    private func load() async {
        guard let api else { return }
        error = nil
        do {
            data = try await api.get("/calendar/week-overview", query: ["start_date": DayString.from(start)])
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load the week overview. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
