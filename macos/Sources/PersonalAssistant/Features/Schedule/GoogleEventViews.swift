import AppKit
import SwiftUI

/// Month view: 6-week grid, up to three items per day ("N more" after that); click a day's number to open it.
struct MonthGrid: View {
    let month: Date
    let items: [ScheduleItem]
    var onSelectDay: (Date) -> Void
    var onSelect: (ScheduleItem) -> Void

    private var cal: Calendar { AppTime.calendar }

    static func gridDays(for month: Date, calendar cal: Calendar) -> [Date] {
        let first = cal.dateInterval(of: .month, for: month)!.start
        let gridStart = cal.dateInterval(of: .weekOfYear, for: first)!.start
        return (0..<42).map { cal.date(byAdding: .day, value: $0, to: gridStart)! }
    }

    var body: some View {
        let days = Self.gridDays(for: month, calendar: cal)
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                ForEach(days.prefix(7), id: \.self) { d in
                    Text(AppTime.format(d, .dateTime.weekday(.abbreviated))).font(.captionText).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity)
                        .accessibilityHidden(true)  // each day says its own weekday
                }
            }
            .padding(.bottom, Space.xs)
            ThemeLine()
            GeometryReader { geo in
                let rowHeight = geo.size.height / 6
                VStack(spacing: 0) {
                    ForEach(0..<6, id: \.self) { row in
                        HStack(spacing: 0) {
                            ForEach(days[(row * 7)..<(row * 7 + 7)], id: \.self) { day in
                                cell(day).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                                    .overlay(alignment: .trailing) { ThemeLine(vertical: true) }
                            }
                        }
                        .frame(height: rowHeight)
                        .overlay(alignment: .bottom) { ThemeLine() }
                    }
                }
            }
        }
        .padding(.horizontal, Layout.page)
    }

    private func cell(_ day: Date) -> some View {
        let inMonth = cal.isDate(day, equalTo: month, toGranularity: .month)
        let start = cal.startOfDay(for: day)
        let end = cal.date(byAdding: .day, value: 1, to: start)!
        let dayItems = items.filter { $0.startAt < end && $0.endAt > start }
            .sorted { ($0.isAllDay ? 0 : 1, $0.startAt) < ($1.isAllDay ? 0 : 1, $1.startAt) }
        let today = cal.isDateInToday(day)
        let dayName = (today ? "Today, " : "") + AppTime.longDate(day, year: !inMonth)
        return VStack(alignment: .leading, spacing: Space.xxs) {
            // The day number opens the day: a click, Tab + Return, or VoiceOver (double-clicking the cell still works).
            Text(AppTime.format(day, .dateTime.day()))
                .font(.secondaryText.weight(today ? .bold : .regular))
                .foregroundStyle(today ? Theme.onAccent : inMonth ? Theme.textPrimary : Theme.textSecondary)
                .frame(width: 24, height: 24)
                .background(today ? Theme.accent : .clear, in: Circle())
                .pressable("\(dayName), \(Self.itemCount(dayItems.count)). Open day") { onSelectDay(day) }
                .help("Open \(AppTime.longDate(day, year: false))")
            ForEach(dayItems.prefix(3)) { item in
                HStack(spacing: Space.xs) {
                    Circle().fill(color(item)).frame(width: 6, height: 6)
                    Text((item.isAllDay ? "" : AppTime.time(item.startAt) + " ") + item.title).lineLimit(1)
                }
                .font(.smallText)
                .foregroundStyle(inMonth ? Theme.textPrimary : Theme.textSecondary)
                .pressable((item.isAllDay ? "" : AppTime.time(item.startAt) + ", ") + item.title
                           + (item.isAllDay ? ", all day" : "") + ", " + AppTime.longDate(day, year: false)) { onSelect(item) }
                .help(item.title)  // repeats a title the cell cuts off
            }
            if dayItems.count > 3 {
                Text("\(dayItems.count - 3) more").font(.smallText).foregroundStyle(.secondary)
                    .pressable("\(dayItems.count - 3) more on \(AppTime.longDate(day, year: false)). Open day") { onSelectDay(day) }
            }
        }
        .padding(Space.xs)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { onSelectDay(day) }
    }

    /// "1 item", "3 items" (the system's plural rules, for strings that aren't shown as `Text`).
    static func itemCount(_ n: Int) -> String {
        String(AttributedString(localized: "^[\(n) item](inflect: true)").characters)
    }

    private func color(_ item: ScheduleItem) -> Color {
        EventColor.of(item)
    }
}

/// Details of a Google Calendar event.
struct GoogleEventDetailView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.api) private var api
    let detail: GoogleEventDetail
    var onChanged: () -> Void = {}
    @State private var editing = false
    @State private var calendars: [GoogleCalendarItem] = []

    var body: some View {
        if editing {
            GoogleEventEditor(detail: detail, start: nil, calendars: calendars) { onChanged(); dismiss() }
        } else {
            details
        }
    }

    private var details: some View {
        Form {
            Section {
                LabeledContent("When", value: whenText)
                if let r = detail.recurrenceText { LabeledContent("Repeats", value: r) }
                LabeledContent("Calendar") {
                    HStack(spacing: Space.sm) {
                        Circle().fill(Color(hex: detail.color)).frame(width: 8, height: 8).accessibilityHidden(true)
                        Text(detail.calendarName ?? detail.calendarId)
                    }
                }
                if let l = detail.location, !l.isEmpty { LabeledContent("Location", value: l) }
                if detail.transparent { LabeledContent("Shows as", value: "Free") }
            }
            if let d = detail.description, !d.isEmpty {
                Section("Description") { Text(d).textSelection(.enabled) }
            }
            if !detail.attendees.isEmpty {
                Section("Guests") {
                    ForEach(detail.attendees, id: \.self) { a in
                        LabeledContent(a.name ?? a.email ?? "Guest", value: Self.responseText(a.response))
                    }
                }
            }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle(detail.title)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } }
            if let link = detail.htmlLink, let url = URL(string: link) {
                ToolbarItem(placement: .automatic) {
                    Button("Open in Google Calendar") { NSWorkspace.shared.open(url) }
                }
            }
            if detail.writable {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Edit…") {
                        Task {
                            calendars = (try? await api?.get("/calendar/calendars")) ?? []
                            editing = true
                        }
                    }
                }
            }
        }
    }

    /// Google's reply codes in words.
    static func responseText(_ r: String?) -> String {
        switch r {
        case "accepted": "Going"
        case "declined": "Not going"
        case "tentative": "Maybe"
        case "needsAction", nil, "": "No reply"
        case let other?: other.capitalized
        }
    }

    private var whenText: String {
        if detail.allDay {
            let cal = AppTime.calendar
            let lastDay = cal.date(byAdding: .day, value: -1, to: detail.endAt) ?? detail.endAt
            return cal.isDate(detail.startAt, inSameDayAs: lastDay)
                ? AppTime.date(detail.startAt, year: true, weekday: true) + " · all day"
                : "\(AppTime.date(detail.startAt, weekday: true)) – \(AppTime.date(lastDay, year: true, weekday: true)) · all day"
        }
        return "\(AppTime.date(detail.startAt, year: true, weekday: true)), \(AppTime.time(detail.startAt)) – \(AppTime.time(detail.endAt))"
    }
}
