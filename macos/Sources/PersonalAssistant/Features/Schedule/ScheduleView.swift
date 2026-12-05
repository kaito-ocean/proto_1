import SwiftUI

/// Calendar: your local events, class times and Google Calendar events together (Day, Week, Month).
struct ScheduleView: View {
    enum Mode: String, CaseIterable, Identifiable { case day = "Day", week = "Week", month = "Month"; var id: String { rawValue } }

    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @AppStorage("scheduleMode") private var mode: Mode = .week
    @State private var anchor = Date.now
    @State private var items: [ScheduleItem] = []
    @State private var courses: [Course] = []
    @State private var calendars: [GoogleCalendarItem] = []
    @State private var status: CalendarStatus?
    @State private var editing: EventItem?
    @State private var deletingItem: ScheduleItem?
    @State private var googleDetail: GoogleEventDetail?
    @State private var newEventStart: Date?
    @State private var findingTime = false
    @State private var showingWeek = false
    @State private var picked: PickedSlot?
    @State private var syncing = false
    @State private var loaded = false
    @State private var loadFailed = false
    @State private var error: String?
    @State private var retry: (() -> Void)?
    @State private var dismissedGoogleError: String?

    private var cal: Calendar { AppTime.calendar }

    var body: some View {
        VStack(spacing: 0) {
            header
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil },
                            onRetry: retry.map { again in { self.error = nil; retry = nil; again() } })
                    .padding(.horizontal, Layout.page).padding(.bottom, Space.sm)
            }
            googleBanner
            if conflictCount > 0 && mode != .month {
                Label("^[\(conflictCount) overlapping item](inflect: true) in this view, shown with an orange outline.",
                      systemImage: "exclamationmark.triangle")
                    .font(.secondaryText).foregroundStyle(Theme.warning)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Layout.page).padding(.bottom, Space.sm)
            }
            if !loaded {
                // Until the first load, never an empty grid: it would read as "nothing scheduled".
                if error == nil { LoadingState(text: "Loading your calendar…").frame(maxHeight: .infinity) }
                else { Spacer() }
            } else if mode == .month {
                MonthGrid(month: anchor, items: items, onSelectDay: { anchor = $0; mode = .day }, onSelect: open)
            } else {
                TimelineGrid(days: days, items: items, courses: courses,
                             onSelect: open, onCreate: { newEventStart = $0 },
                             onToggleDone: toggleDone, onDelete: { deletingItem = $0 })
            }
        }
        .navigationTitle("Calendar")
        .confirmDelete($deletingItem, title: { "Delete “\($0.title)”?" }) { delete($0) }
        .task(id: "\(mode)|\(DayString.from(anchor))|\(events.dataVersion)") { await load() }
        .sheet(item: $editing) { ev in EventEditor(event: ev, start: nil) { events.dataChanged() } }
        .sheet(item: $googleDetail) { d in GoogleEventDetailView(detail: d) { events.dataChanged() } }
        .sheet(item: Binding(get: { newEventStart.map { IdentifiedDate(date: $0) } }, set: { newEventStart = $0?.date })) {
            NewEventSheet(start: $0.date) { events.dataChanged() }
        }
        .sheet(isPresented: $findingTime) {
            FindTimeSheet { slot, title, minutes in
                Task {  // open the editor once this sheet has closed
                    try? await Task.sleep(for: .milliseconds(350))
                    picked = PickedSlot(start: slot.start, title: title, minutes: minutes)
                }
            }
        }
        .sheet(isPresented: $showingWeek) {
            WeekOverviewSheet(start: mode == .week ? days.first! : cal.startOfDay(for: .now)) { s in
                Task {
                    try? await Task.sleep(for: .milliseconds(350))
                    if let start = s.slotStart {
                        picked = PickedSlot(start: start, title: s.for, minutes: min(s.minutes, 180))
                    }
                }
            }
        }
        .sheet(item: $picked) { p in
            NewEventSheet(start: p.start, title: p.title, durationMinutes: p.minutes) { events.dataChanged() }
        }
    }

    private var header: some View {
        PageActions {
            PageTabs(selection: $mode, tabs: Mode.allCases, label: "Calendar view")
            ControlGroup {
                Button { shift(-1) } label: { Image(systemName: "chevron.left") }
                    .help("Previous \(unitName)").accessibilityLabel("Previous \(unitName)")
                Button("Today") { anchor = .now }.help("Go to today")
                Button { shift(1) } label: { Image(systemName: "chevron.right") }
                    .help("Next \(unitName)").accessibilityLabel("Next \(unitName)")
            }
            .fixedSize()
            Text(title).font(.sectionTitle).padding(.leading, Space.xs).lineLimit(1)
                .help(title)  // repeats the range if a narrow window cuts it off
                .accessibilityAddTraits(.isHeader)
        } trailing: {
            googleControls
            ControlGroup {
                Button { showingWeek = true } label: { Image(systemName: "chart.bar.doc.horizontal") }
                    .help("Week overview").accessibilityLabel("Week overview")
                Button { findingTime = true } label: { Image(systemName: "sparkle.magnifyingglass") }
                    .help("Find free time").accessibilityLabel("Find free time")
            }
            .fixedSize()
            Button { newEventStart = defaultNewStart } label: { Label("New Event", systemImage: "plus") }
                .primaryAction()
        }
    }

    @ViewBuilder private var googleControls: some View {
        if let s = status, s.connected {
            let synced = s.syncedAt.map { "Last synced \(AppTime.time($0))" } ?? "Not synced yet"
            ControlGroup {
                Button { Task { await syncNow() } } label: {
                    if syncing { ProgressView().controlSize(.small) } else { Image(systemName: "arrow.triangle.2.circlepath") }
                }
                .disabled(syncing)
                .help("Sync with Google Calendar now")
                .accessibilityLabel("Sync with Google Calendar now")
                .accessibilityValue(syncing ? "Syncing" : synced)
                Menu {
                    // The last sync time is shown here as well, so it isn't only in a tooltip.
                    Text(synced)
                    Divider()
                    ForEach(calendars) { c in
                        Toggle(isOn: Binding(get: { c.selected }, set: { v in Task { await select(c, v) } })) {
                            Text(c.summary + (c.writable ? "" : " (read-only)"))
                        }
                    }
                } label: { Image(systemName: "calendar") }
                .help("Calendars to show").accessibilityLabel("Calendars to show")
            }
            .fixedSize()
        } else if status?.needsReauth != true, status?.clientConfigured == true {
            // Not connected: a click (or Return) shows why, instead of a hover-only tooltip.
            Menu {
                Text("Google Calendar isn’t connected. Connect it in Settings › Integrations.")
            } label: { Image(systemName: "calendar.badge.exclamationmark") }
            .menuIndicator(.hidden)
            .fixedSize()
            .help("Google Calendar isn’t connected")
            .accessibilityLabel("Google Calendar isn’t connected. Connect it in Settings, Integrations.")
        }
    }

    /// Google problems in words, under the actions row: expired access, or a failed sync with Try Again.
    @ViewBuilder private var googleBanner: some View {
        if let s = status, s.needsReauth {
            ErrorBanner(message: "Google Calendar access has expired, so Google events can’t update. Reconnect in Settings › Integrations."
                        + (s.error.map { " (\($0))" } ?? ""))
                .padding(.horizontal, Layout.page).padding(.bottom, Space.sm)
        } else if let s = status, s.connected, let e = s.error, e != dismissedGoogleError {
            ErrorBanner(message: "Couldn’t sync with Google Calendar. Try again, or reconnect in Settings › Integrations if it keeps failing. (\(e))",
                        onDismiss: { dismissedGoogleError = e }, onRetry: { Task { await syncNow() } })
                .padding(.horizontal, Layout.page).padding(.bottom, Space.sm)
        }
    }

    private var unitName: String { mode == .day ? "day" : mode == .week ? "week" : "month" }

    private var days: [Date] {
        switch mode {
        case .day: return [cal.startOfDay(for: anchor)]
        case .week:
            let start = cal.dateInterval(of: .weekOfYear, for: anchor)!.start
            return (0..<7).map { cal.date(byAdding: .day, value: $0, to: start)! }
        case .month:
            return MonthGrid.gridDays(for: anchor, calendar: cal)
        }
    }

    private var title: String {
        switch mode {
        case .day: return AppTime.longDate(anchor, year: false)
        case .week:
            let d = days
            return "\(AppTime.date(d.first!)) – \(AppTime.date(d.last!, year: true))"
        case .month: return AppTime.format(anchor, .dateTime.month(.wide).year())
        }
    }

    private var conflictCount: Int { items.filter { !$0.conflictsWith.isEmpty }.count }

    private var defaultNewStart: Date {
        let base = mode == .day ? anchor : .now
        let hour = max(8, min(20, cal.component(.hour, from: .now) + 1))
        return cal.date(bySettingHour: hour, minute: 0, second: 0, of: base)!
    }

    private func shift(_ n: Int) {
        let unit: Calendar.Component = mode == .day ? .day : mode == .week ? .weekOfYear : .month
        anchor = cal.date(byAdding: unit, value: n, to: anchor)!
    }

    private func load() async {
        guard let api else { return }
        do {
            async let s: [ScheduleItem] = api.get("/schedule", query: ["start": DayString.from(days.first!),
                                                                     "end": DayString.from(days.last!)])
            async let c: [Course] = api.get("/courses")
            async let st: CalendarStatus = api.get("/calendar/status")
            (items, courses) = try await (s, c)
            status = try? await st
            if status?.connected == true { calendars = (try? await api.get("/calendar/calendars")) ?? calendars }
            loaded = true
            if loadFailed { error = nil; retry = nil; loadFailed = false }  // other errors stay until dismissed
        } catch is CancellationError {
        } catch {
            fail("load the calendar", error) { Task { await load() } }
            loadFailed = true
        }
    }

    /// Shows what failed and what to do next, then the system detail ("Couldn’t X. Try again in a moment. (…)").
    private func fail(_ what: String, _ error: Error, next: String = "Try again in a moment.", retry: (() -> Void)? = nil) {
        self.error = "Couldn’t \(what). \(next) (\(error.localizedDescription))"
        self.retry = retry
    }

    private func syncNow() async {
        guard let api else { return }
        syncing = true
        defer { syncing = false }
        struct R: Decodable { let error: String? }
        do {
            let r: R = try await api.post("/calendar/sync", [String: String]())
            dismissedGoogleError = nil
            if let e = r.error {
                error = "Couldn’t sync with Google Calendar. Try again, or reconnect in Settings › Integrations if it keeps failing. (\(e))"
                retry = { Task { await syncNow() } }
            }
            events.dataChanged()
        } catch {
            fail("sync with Google Calendar", error) { Task { await syncNow() } }
        }
    }

    private func select(_ c: GoogleCalendarItem, _ on: Bool) async {
        guard let api else { return }
        struct Body: Encodable { let id: String; let selected: Bool }
        do {
            let _: GoogleCalendarItem? = try await api.patch("/calendar/calendars", Body(id: c.id, selected: on))
        } catch {
            fail("\(on ? "show" : "hide") the “\(c.summary)” calendar", error) { Task { await select(c, on) } }
        }
        events.dataChanged()
    }

    private func open(_ item: ScheduleItem) {
        guard let api else { return }
        if let ref = item.googleRef {
            Task {
                do { googleDetail = try await api.get("/calendar/events/\(ref)") } catch {
                    fail("open “\(item.title)”", error) { open(item) }
                }
            }
            return
        }
        guard let id = item.eventId else { return }
        Task {
            do { editing = try await api.get("/events/\(id)") } catch {
                fail("open “\(item.title)”", error) { open(item) }
            }
        }
    }

    private func toggleDone(_ item: ScheduleItem) {
        guard let api, let id = item.eventId else { return }
        Task {
            do {
                let _: EventItem = try await api.patch("/events/\(id)", ["completed": !item.completed])
                events.dataChanged()
            } catch {
                fail("mark “\(item.title)” \(item.completed ? "not done" : "done")", error) { toggleDone(item) }
            }
        }
    }

    private func delete(_ item: ScheduleItem) {
        guard let api, let id = item.eventId else { return }
        Task {
            do { try await api.delete("/events/\(id)"); events.dataChanged() } catch {
                fail("delete “\(item.title)”", error) { delete(item) }
            }
        }
    }
}

struct IdentifiedDate: Identifiable { let date: Date; var id: Date { date } }

struct PickedSlot: Identifiable {
    let start: Date
    let title: String
    let minutes: Int
    var id: Date { start }
}

/// Hour grid with one column per day. Overlapping blocks are placed side by side.
struct TimelineGrid: View {
    let days: [Date]
    let items: [ScheduleItem]
    let courses: [Course]
    var onSelect: (ScheduleItem) -> Void
    var onCreate: (Date) -> Void
    var onToggleDone: (ScheduleItem) -> Void
    var onDelete: (ScheduleItem) -> Void

    private let startHour = 0   // the whole day, so night and early-morning events sit at their real times
    private let endHour = 24
    private let hourHeight: CGFloat = 52
    private let gutter: CGFloat = 52
    private var cal: Calendar { AppTime.calendar }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                Color.clear.frame(width: gutter, height: 1)
                ForEach(days, id: \.self) { day in
                    let today = cal.isDateInToday(day)
                    VStack(spacing: Space.xxs) {
                        Text(AppTime.format(day, .dateTime.weekday(.abbreviated))).font(.captionText).foregroundStyle(.secondary)
                        Text(AppTime.format(day, .dateTime.day()))
                            .font(.sectionTitle)
                            .foregroundStyle(today ? Theme.onAccent : Theme.textPrimary)
                            .frame(width: 28, height: 28)
                            .background(today ? Theme.accent : .clear, in: Circle())
                    }
                    .frame(maxWidth: .infinity)
                    // One heading per day for VoiceOver, saying "today" (on screen only the accent circle shows it).
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel((today ? "Today, " : "") + AppTime.longDate(day, year: false))
                    .accessibilityAddTraits(.isHeader)
                }
            }
            .padding(.bottom, Space.sm).padding(.trailing, Space.md)
            if items.contains(where: \.isAllDay) { allDayRow.padding(.trailing, Space.md) }
            ThemeLine()
            // Opens around 8 AM with a default anchor. The scroll view is pinned to the height it's offered: on its
            // own it reported a minimum taller than the window, which made the whole split view overflow and pushed
            // the sidebar rows and these headers off screen.
            ScrollView {
                HStack(alignment: .top, spacing: 0) {
                    hourLabels
                    ForEach(days, id: \.self) { day in dayColumn(day) }
                }
                .frame(height: CGFloat(endHour - startHour) * hourHeight)
                .padding(.top, Space.sm)        // room for the first hour's label
                .padding(.trailing, Space.md)  // the last day's events don't touch the window edge
            }
            .defaultScrollAnchor(UnitPoint(x: 0, y: CGFloat(8 - startHour) / CGFloat(endHour - startHour)))
            .frame(minHeight: 0, maxHeight: .infinity)
        }
    }

    private var allDayRow: some View {
        HStack(alignment: .top, spacing: 0) {
            Text("all-day").font(.smallText).foregroundStyle(.secondary).frame(width: gutter - 6, alignment: .trailing)
                .padding(.trailing, Space.sm)
                .accessibilityHidden(true)  // each chip says "all day"
            ForEach(days, id: \.self) { day in
                VStack(spacing: Space.xxs) {
                    ForEach(items.filter { $0.isAllDay && covers($0, day) }) { item in
                        Text(item.title).font(.smallText.weight(.medium)).lineLimit(1)
                            .padding(.horizontal, Space.xs).padding(.vertical, Space.xxs)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(EventColor.of(item).opacity(0.34),
                                        in: RoundedRectangle(cornerRadius: Radius.xs, style: .continuous))
                            .pressable("\(item.title), all day, \(AppTime.longDate(day, year: false))") { onSelect(item) }
                            .help(item.title)  // repeats a title the chip cuts off
                    }
                }
                .padding(.horizontal, Space.xxs)
                .frame(maxWidth: .infinity)
            }
        }
        .padding(.bottom, Space.sm)
    }

    private func covers(_ item: ScheduleItem, _ day: Date) -> Bool {
        let start = cal.startOfDay(for: day)
        let end = cal.date(byAdding: .day, value: 1, to: start)!
        return item.startAt < end && item.endAt > start
    }

    private var hourLabels: some View {
        VStack(spacing: 0) {
            ForEach(startHour..<endHour, id: \.self) { h in
                Text(cal.date(bySettingHour: h, minute: 0, second: 0, of: .now)!.formatted(AppTime.style(.dateTime.hour())))
                    .font(.smallText).foregroundStyle(.secondary)
                    .frame(width: gutter - 6, height: hourHeight, alignment: .topTrailing)
                    .offset(y: -6)
            }
        }
        .frame(width: gutter)
    }

    private func dayColumn(_ day: Date) -> some View {
        // Events that run past midnight show on both days, each part at its real times.
        let dayItems = items.filter { !$0.isAllDay && (cal.isDate($0.startAt, inSameDayAs: day) || covers($0, day)) }
        let lanes = Self.lanes(for: dayItems)
        return GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                VStack(spacing: 0) {
                    ForEach(startHour..<endHour, id: \.self) { h in
                        Rectangle().fill(.clear)
                            .frame(height: hourHeight)
                            .overlay(alignment: .top) { Rectangle().fill(Theme.border).frame(height: 1) }
                            .contentShape(Rectangle())
                            .onTapGesture(count: 2) { onCreate(cal.date(bySettingHour: h, minute: 0, second: 0, of: day)!) }
                    }
                }
                if cal.isDateInToday(day), (startHour..<endHour).contains(cal.component(.hour, from: .now)) {
                    nowLine(width: geo.size.width)
                }
                ForEach(dayItems) { item in
                    let (lane, count) = lanes[item.id] ?? (0, 1)
                    let w = geo.size.width / CGFloat(count)
                    let part = span(item, on: day)
                    let h = max(height(part) - 2, 18)   // a 2-pt gap keeps back-to-back events apart
                    block(item, day: day, height: h)
                        .frame(width: max(w - 3, 10), height: h)
                        .offset(x: CGFloat(lane) * w + 1, y: y(part.start) + 1)
                }
            }
        }
        .overlay(alignment: .leading) { ThemeLine(vertical: true) }
        .frame(maxWidth: .infinity)
    }

    /// The current time. Accent, like today's date above it: red (danger) is kept for overdue and failed things.
    private func nowLine(width: CGFloat) -> some View {
        Rectangle().fill(Theme.accent).frame(width: width, height: 1.5).offset(y: y(.now))
            .accessibilityHidden(true)
    }

    private func block(_ item: ScheduleItem, day: Date, height: CGFloat) -> some View {
        let color = EventColor.of(item)
        let time = "\(AppTime.time(item.startAt))\(item.location.map { " · \($0)" } ?? "")"
        let compact = height < 36   // about 40 minutes or less: one line, so nothing spills into the next event
        // Done and "show as free" events get a lighter fill; their text stays fully readable (never dimmed).
        let fill = item.completed ? 0.12 : item.transparent == true ? 0.18 : 0.34
        let shape = RoundedRectangle(cornerRadius: Radius.sm, style: .continuous)
        let content = Group {
            if compact {
                (Text(item.title).font(.captionText.weight(.semibold)).strikethrough(item.completed)
                 + Text("  " + AppTime.time(item.startAt)).font(.smallText).foregroundStyle(Theme.textSecondary))
                    .lineLimit(1)
                    .padding(.leading, Space.sm).padding(.trailing, Space.xs)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: height < 24 ? .leading : .topLeading)
                    .padding(.top, height < 24 ? 0 : Space.xs)
            } else {
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.title).font(.captionText.weight(.semibold)).lineLimit(height < 52 ? 1 : 2).strikethrough(item.completed)
                    Text(time).font(.smallText).foregroundStyle(Theme.textSecondary).lineLimit(1)
                }
                .padding(.leading, Space.sm).padding([.top, .trailing, .bottom], Space.xs)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
        }
        .clipped()
        .background(color.opacity(fill), in: shape)
        .overlay(alignment: .leading) {
            Rectangle().fill(color).frame(width: 3).clipShape(RoundedRectangle(cornerRadius: Radius.xs, style: .continuous))
        }
        .overlay(shape.strokeBorder(item.conflictsWith.isEmpty ? .clear : Theme.warning, lineWidth: 1.5))
        .help(item.isGoogle ? "\(item.title) · \(item.calendarName ?? "Google Calendar")" : item.title)
        .contextMenu {
            if item.isGoogle {
                Button("Details…") { onSelect(item) }
            } else if item.isClass {
                Text("Edit class times in Academics › Classes")
            } else {
                Button("Edit…") { onSelect(item) }
                Button(item.completed ? "Mark as Not Done" : "Mark as Done") { onToggleDone(item) }
                Divider()
                Button("Delete…", role: .destructive) { onDelete(item) }
            }
        }
        return Group {
            if item.isClass {
                // A class has nothing to open here (its times live in Academics), so it isn't a button: VoiceOver
                // reads it with the hint that the tooltip used to carry alone.
                content
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(spoken(item, day: day) + ", class. Edit its times in Academics, Classes.")
            } else {
                content
                    .pressable(spoken(item, day: day)) { onSelect(item) }
                    .accessibilityActions {
                        if !item.isGoogle {
                            Button(item.completed ? "Mark as Not Done" : "Mark as Done") { onToggleDone(item) }
                            Button("Delete…") { onDelete(item) }
                        }
                    }
            }
        }
    }

    /// What VoiceOver says for an event block: title, day and times, place, and states shown on screen only by
    /// look (a clash is an outline, "show as free" a lighter fill).
    private func spoken(_ item: ScheduleItem, day: Date) -> String {
        var parts = [item.title, AppTime.longDate(day, year: false),
                     "\(AppTime.time(item.startAt)) to \(AppTime.time(item.endAt))"]
        if let place = item.location { parts.append(place) }
        if item.isGoogle { parts.append(item.calendarName ?? "Google Calendar") }
        if item.completed { parts.append("done") }
        if item.transparent == true { parts.append("shown as free") }
        if !item.conflictsWith.isEmpty { parts.append("clashes with another event") }
        return parts.joined(separator: ", ")
    }

    private func y(_ date: Date) -> CGFloat {
        let c = cal.dateComponents([.hour, .minute], from: date)
        let hours = Double(c.hour! - startHour) + Double(c.minute!) / 60
        return CGFloat(max(0, hours)) * hourHeight
    }

    /// The part of an event that falls on `day` (an overnight event is split at midnight).
    private func span(_ item: ScheduleItem, on day: Date) -> (start: Date, end: Date) {
        let start = cal.startOfDay(for: day)
        let end = cal.date(byAdding: .day, value: 1, to: start)!
        return (max(item.startAt, start), min(item.endAt, end))
    }

    private func height(_ part: (start: Date, end: Date)) -> CGFloat {
        CGFloat(max(0, part.end.timeIntervalSince(part.start)) / 3600) * hourHeight
    }

    /// Assign each item a lane so overlapping items sit next to each other.
    nonisolated static func lanes(for items: [ScheduleItem]) -> [String: (Int, Int)] {
        var result: [String: (Int, Int)] = [:]
        var group: [ScheduleItem] = []
        var laneEnds: [Date] = []
        var groupEnd = Date.distantPast
        func closeGroup() {
            for it in group { result[it.id] = (result[it.id]!.0, laneEnds.count) }
            group = []; laneEnds = []
        }
        for item in items.sorted(by: { ($0.startAt, $0.endAt) < ($1.startAt, $1.endAt) }) {
            if item.startAt >= groupEnd { closeGroup() }
            if let free = laneEnds.firstIndex(where: { $0 <= item.startAt }) {
                laneEnds[free] = item.endAt
                result[item.id] = (free, 1)
            } else {
                laneEnds.append(item.endAt)
                result[item.id] = (laneEnds.count - 1, 1)
            }
            group.append(item)
            groupEnd = max(groupEnd, item.endAt)
        }
        closeGroup()
        return result
    }
}

struct EventEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let event: EventItem?
    let start: Date?
    var onSaved: () -> Void

    @State private var input = EventInput(title: "", startAt: .now, endAt: .now.addingTimeInterval(3600))
    @State private var courses: [Course] = []
    @State private var error: String?
    @State private var confirmDelete = false
    @State private var prefilled = false

    static let categories = ["study", "class", "workout", "work", "personal", "other"]

    var body: some View {
        Form {
            TextField("Title", text: $input.title, prompt: Text("e.g. Study accounting"))
            DatePicker("Starts", selection: $input.startAt)
            DatePicker("Ends", selection: $input.endAt, in: input.startAt.addingTimeInterval(60)...)
            Picker("Category", selection: Binding($input.category, default: "")) {
                Text("None").tag("")
                ForEach(Self.categories, id: \.self) { Text($0.capitalized).tag($0) }
            }
            Picker("Course", selection: $input.courseId) {
                Text("None").tag(Int?.none)
                ForEach(courses) { Text($0.name).tag(Int?.some($0.id)) }
            }
            TextField("Location", text: Binding($input.location, default: ""), prompt: Text("Optional"))
            TextField("Notes", text: Binding($input.description, default: ""), prompt: Text("Optional"), axis: .vertical).lineLimit(2...6)
            if event != nil { Toggle("Completed", isOn: $input.completed) }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .frame(minHeight: 520, idealHeight: 580)
        .sheetTitle(event == nil ? "New Event" : "Edit Event")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if let event {
                ToolbarItem(placement: .destructiveAction) {
                    Button("Delete…", role: .destructive) { confirmDelete = true }
                }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(event == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .confirmationDialog("Delete “\(event?.title ?? "")”?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let event { Task { await delete(event) } } }
            Button("Cancel", role: .cancel) {}
        } message: { Text("This can’t be undone.") }
        .onChange(of: input.startAt) { old, new in
            // Moving the start keeps the duration (not while the sheet fills itself in).
            if prefilled { input.endAt = new.addingTimeInterval(max(60, input.endAt.timeIntervalSince(old))) }
        }
        .task {
            courses = (try? await api?.get("/courses")) ?? []
            if let e = event {
                input = EventInput(title: e.title, description: e.description, startAt: e.startAt, endAt: e.endAt,
                                   category: e.category, location: e.location, courseId: e.courseId, completed: e.completed)
            } else if let start {
                input.startAt = start
                input.endAt = start.addingTimeInterval(3600)
            }
            try? await Task.sleep(for: .milliseconds(50))
            prefilled = true
        }
    }

    private func save() async {
        guard let api else { return }
        var body = input
        body.title = body.title.trimmingCharacters(in: .whitespaces)
        for kp in [\EventInput.category, \.location, \.description] where body[keyPath: kp]?.isEmpty == true {
            body[keyPath: kp] = nil
        }
        do {
            if let event {
                let _: EventItem = try await api.patch("/events/\(event.id)", body)
            } else {
                let _: EventItem = try await api.post("/events", body)
            }
            onSaved(); dismiss()
        } catch {
            self.error = "Couldn’t save the event. Check the details, then try again. (\(error.localizedDescription))"
        }
    }

    private func delete(_ e: EventItem) async {
        do { try await api?.delete("/events/\(e.id)"); onSaved(); dismiss() } catch {
            self.error = "Couldn’t delete “\(e.title)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
