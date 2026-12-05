import SwiftUI

/// Picks the right editor for a new event: Google Calendar when connected, otherwise "this Mac only".
struct NewEventSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let start: Date?
    var title: String = ""
    var durationMinutes: Int? = nil
    var onSaved: () -> Void
    @State private var calendars: [GoogleCalendarItem]?
    @State private var connected: Bool?

    var body: some View {
        Group {
            if connected == true, let calendars {
                GoogleEventEditor(detail: nil, start: start, calendars: calendars, suggestedTitle: title,
                                  durationMinutes: durationMinutes, onSaved: onSaved)
            } else if connected == false {
                EventEditor(event: nil, start: start, onSaved: onSaved)
            } else {
                LoadingState(text: "Checking your calendars…")
                    .frame(width: SheetWidth.wide, height: 200)
                    .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            }
        }
        .task {
            let st: CalendarStatus? = try? await api?.get("/calendar/status")
            if st?.connected == true {
                calendars = (try? await api?.get("/calendar/calendars")) ?? []
                connected = calendars?.contains(where: \.writable) == true
            } else {
                connected = false
            }
        }
    }
}

/// Create or edit a Google Calendar event.
struct GoogleEventEditor: View {
    enum Repeat: String, CaseIterable, Identifiable {
        case never = "Never", daily = "Every day", weekdays = "Every weekday (Mon–Fri)", weekly = "Every week",
             monthly = "Every month", keep = "Keep current rule"
        var id: String { rawValue }
    }

    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let detail: GoogleEventDetail?
    let start: Date?
    let calendars: [GoogleCalendarItem]
    var suggestedTitle: String = ""
    var durationMinutes: Int? = nil
    var onSaved: () -> Void

    static let localCalendar = "__local__"

    @State private var title = ""
    @State private var calendarId = ""
    @State private var allDay = false
    @State private var startAt = Date.now
    @State private var endAt = Date.now.addingTimeInterval(3600)
    @State private var startDay = Date.now
    @State private var endDay = Date.now
    @State private var location = ""
    @State private var notes = ""
    @State private var repeatRule: Repeat = .never
    @State private var weekdays: Set<Int> = []  // 0 = Monday
    @State private var repeatEnds = false
    @State private var repeatUntil = Date.now.addingTimeInterval(86400 * 90)
    @State private var reminder = -1  // -1 = calendar default, 0 = none
    @State private var guests = ""
    @State private var showAsFree = false
    @State private var conflicts: [String] = []
    @State private var askScope = false
    @State private var confirmDelete = false
    @State private var saving = false
    @State private var error: String?
    @State private var prefilled = false  // don't treat the initial fill as the user moving the start

    private var isEdit: Bool { detail != nil }
    private var isRecurring: Bool { detail?.recurringEventId != nil }
    private static let dayCodes = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]

    var body: some View {
        Form {
            Section {
                TextField("Title", text: $title, prompt: Text("e.g. Gym, Study session"))
                Picker("Calendar", selection: $calendarId) {
                    ForEach(calendars.filter(\.writable)) { c in
                        Label { Text(c.summary) } icon: { Image(systemName: "circle.fill").foregroundStyle(Color(hex: c.color)) }
                            .tag(c.id)
                    }
                    if !isEdit {
                        Text("This Mac only (not in Google)").tag(Self.localCalendar)
                    }
                }
                .disabled(isEdit)
            }
            Section {
                Toggle("All day", isOn: $allDay)
                if allDay {
                    DatePicker("Starts", selection: $startDay, displayedComponents: .date)
                    DatePicker("Ends", selection: $endDay, in: startDay..., displayedComponents: .date)
                } else {
                    DatePicker("Starts", selection: $startAt)
                    DatePicker("Ends", selection: $endAt, in: startAt.addingTimeInterval(60)...)
                    LabeledContent("Duration") {
                        Picker("Duration", selection: Binding(
                            get: { Int(endAt.timeIntervalSince(startAt) / 60) },
                            set: { endAt = startAt.addingTimeInterval(Double($0 * 60)) })) {
                            let current = Int(endAt.timeIntervalSince(startAt) / 60)
                            if ![15, 30, 45, 60, 90, 120, 180, 240].contains(current) {
                                Text(DurationText.text(seconds: current * 60)).tag(current)
                            }
                            ForEach([15, 30, 45, 60, 90, 120, 180, 240], id: \.self) { m in
                                Text(DurationText.text(seconds: m * 60)).tag(m)
                            }
                        }
                        .labelsHidden().fixedSize()
                    }
                }
                if !conflicts.isEmpty {
                    Label("Overlaps: " + conflicts.joined(separator: ", "), systemImage: "exclamationmark.triangle")
                        .foregroundStyle(Theme.warning).font(.secondaryText)
                }
            }
            if calendarId != Self.localCalendar {
                Section {
                    Picker("Repeat", selection: $repeatRule) {
                        ForEach(Repeat.allCases.filter { $0 != .keep || detail?.recurrence != nil }) { Text($0.rawValue).tag($0) }
                    }
                    if repeatRule == .weekly {
                        LabeledContent("On") {
                            HStack {
                                ForEach(0..<7, id: \.self) { i in
                                    Toggle(CourseMeeting.weekdayNames[i].prefix(2), isOn: Binding(
                                        get: { weekdays.contains(i) },
                                        set: { if $0 { weekdays.insert(i) } else { weekdays.remove(i) } }))
                                    .toggleStyle(.button)
                                    .accessibilityLabel(CourseMeeting.weekdayNames[i])  // "Monday", not "Mo"
                                }
                            }
                        }
                    }
                    if repeatRule != .never && repeatRule != .keep {
                        Toggle("Ends", isOn: $repeatEnds)
                        if repeatEnds { DatePicker("On", selection: $repeatUntil, displayedComponents: .date) }
                    }
                    if isRecurring { Text(detail?.recurrenceText.map { "Currently: \($0)" } ?? "").font(.captionText).foregroundStyle(.secondary) }
                    Picker("Reminder", selection: $reminder) {
                        Text("Calendar default").tag(-1)
                        Text("None").tag(0)
                        Text("10 minutes before").tag(10)
                        Text("30 minutes before").tag(30)
                        Text("1 hour before").tag(60)
                        Text("1 day before").tag(1440)
                    }
                    Toggle("Show as free", isOn: $showAsFree)
                }
            }
            Section {
                TextField("Location", text: $location, prompt: Text("Optional"))
                TextField("Notes", text: $notes, prompt: Text("Optional"), axis: .vertical).lineLimit(2...6)
                if calendarId != Self.localCalendar {
                    TextField("Guests", text: $guests, prompt: Text("Email addresses, separated by commas"))
                    if !guests.trimmingCharacters(in: .whitespaces).isEmpty {
                        Text("Google will email an invitation to each guest.").font(.captionText).foregroundStyle(.secondary)
                    }
                }
            }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil }) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.wide)
        .frame(minHeight: 620, idealHeight: 720)
        .sheetTitle(isEdit ? "Edit Event" : "New Event")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if isEdit {
                ToolbarItem(placement: .destructiveAction) {
                    Button("Delete…", role: .destructive) { confirmDelete = true }
                }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(saving ? "Saving…" : (isEdit ? "Save" : "Add")) {
                    if isRecurring { askScope = true } else { Task { await save(scope: nil) } }
                }
                .disabled(title.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
        }
        .confirmationDialog("Save changes to “\(title)”?", isPresented: $askScope, titleVisibility: .visible) {
            // A new repeat rule always applies to the whole series, so "this event only" isn't offered then
            // (it would quietly drop the new rule).
            if repeatRule == .keep {
                Button("Save This Event Only") { Task { await save(scope: "this") } }
            }
            Button("Save All Events in the Series") { Task { await save(scope: "series") } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(repeatRule != .keep ? "This event repeats. A new repeat rule changes the whole series."
                                     : "This event repeats. Which events should change?")
        }
        .confirmationDialog("Delete “\(title)”?", isPresented: $confirmDelete, titleVisibility: .visible) {
            if isRecurring {
                Button("Delete This Event Only", role: .destructive) { Task { await delete(scope: "this") } }
                Button("Delete All Events in the Series", role: .destructive) { Task { await delete(scope: "series") } }
            } else {
                Button("Delete", role: .destructive) { Task { await delete(scope: nil) } }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("It’s removed from Google Calendar\(detail?.attendees.isEmpty == false ? " and guests are notified" : ""). This can’t be undone.")
        }
        .onAppear(perform: prefill)
        .onChange(of: startAt) { old, new in
            // Moving the start keeps the duration (but not while the sheet fills itself in).
            if prefilled { endAt = new.addingTimeInterval(max(60, endAt.timeIntervalSince(old))) }
        }
        .onChange(of: startDay) { _, new in if endDay < new { endDay = new } }
        .task(id: "\(startAt)|\(endAt)|\(allDay)") { await checkConflicts() }
    }

    // MARK: Setup

    private func prefill() {
        defer { Task { @MainActor in prefilled = true } }
        let cal = AppTime.calendar
        calendarId = calendars.first(where: { $0.primary && $0.writable })?.id ?? calendars.first(where: \.writable)?.id ?? Self.localCalendar
        guard let d = detail else {
            title = suggestedTitle
            if let start { startAt = start; endAt = start.addingTimeInterval(Double((durationMinutes ?? 60) * 60)) }
            startDay = cal.startOfDay(for: startAt)
            endDay = startDay
            weekdays = [weekdayIndex(startAt)]
            return
        }
        title = d.title
        calendarId = d.calendarId
        allDay = d.allDay
        startAt = d.startAt
        endAt = d.endAt
        startDay = d.startAt
        endDay = cal.date(byAdding: .day, value: -1, to: d.endAt) ?? d.endAt
        location = d.location ?? ""
        notes = d.description ?? ""
        guests = d.attendees.compactMap(\.email).joined(separator: ", ")
        showAsFree = d.transparent
        repeatRule = d.recurrence == nil ? .never : .keep
        weekdays = [weekdayIndex(d.startAt)]
    }

    private func weekdayIndex(_ d: Date) -> Int { (AppTime.calendar.component(.weekday, from: d) + 5) % 7 }

    // MARK: Building the request

    private var rrule: [String]? {
        var base: String
        switch repeatRule {
        case .never: return []
        case .keep: return nil
        case .daily: base = "RRULE:FREQ=DAILY"
        case .weekdays: base = "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
        case .weekly:
            let days = (weekdays.isEmpty ? [weekdayIndex(allDay ? startDay : startAt)] : weekdays.sorted()).map { Self.dayCodes[$0] }
            base = "RRULE:FREQ=WEEKLY;BYDAY=" + days.joined(separator: ",")
        case .monthly: base = "RRULE:FREQ=MONTHLY"
        }
        if repeatEnds {
            let c = AppTime.calendar.dateComponents([.year, .month, .day], from: repeatUntil)
            base += String(format: ";UNTIL=%04d%02d%02dT235959Z", c.year!, c.month!, c.day!)
        }
        return [base]
    }

    private var guestList: [String] {
        guests.split(whereSeparator: { $0 == "," || $0 == " " || $0 == ";" }).map(String.init).filter { !$0.isEmpty }
    }

    private func fields(onlyChanged: Bool) -> [String: JSONValue] {
        var f: [String: JSONValue] = [:]
        func set(_ key: String, _ value: JSONValue, changed: Bool) { if !onlyChanged || changed { f[key] = value } }
        let d = detail
        set("title", .string(title.trimmingCharacters(in: .whitespaces)), changed: title != d?.title)
        if allDay {
            let timesChanged = d == nil || !d!.allDay || !AppTime.calendar.isDate(startDay, inSameDayAs: d!.startAt)
                || !AppTime.calendar.isDate(endDay, inSameDayAs: AppTime.calendar.date(byAdding: .day, value: -1, to: d!.endAt)!)
            if timesChanged {
                f["all_day"] = .bool(true)
                f["start_date"] = .string(DayString.from(startDay))
                f["end_date"] = .string(DayString.from(endDay))
            }
        } else {
            let timesChanged = d == nil || d!.allDay || startAt != d!.startAt || endAt != d!.endAt
            if timesChanged {
                if d?.allDay == true || d == nil { f["all_day"] = .bool(false) }
                f["start"] = .string(AppTime.isoWithOffset(startAt))
                f["end"] = .string(AppTime.isoWithOffset(endAt))
            }
        }
        set("location", .string(location), changed: location != (d?.location ?? ""))
        set("description", .string(notes), changed: notes != (d?.description ?? ""))
        let oldGuests = d?.attendees.compactMap(\.email) ?? []
        if !onlyChanged ? !guestList.isEmpty : guestList != oldGuests { f["attendees"] = .array(guestList.map(JSONValue.string)) }
        if let rr = rrule, !(onlyChanged && rr.isEmpty && d?.recurrence == nil) {
            if !(rr.isEmpty && d == nil) { f["recurrence"] = .array(rr.map(JSONValue.string)) }
        }
        if reminder >= 0 { f["reminder_minutes"] = .array(reminder == 0 ? [] : [.int(reminder)]) }
        set("show_as_free", .bool(showAsFree), changed: showAsFree != (d?.transparent ?? false))
        return f
    }

    // MARK: Actions

    private func save(scope: String?) async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        do {
            if calendarId == Self.localCalendar {
                var input = EventInput(title: title, startAt: allDay ? AppTime.calendar.startOfDay(for: startDay) : startAt,
                                       endAt: allDay ? AppTime.calendar.date(byAdding: .day, value: 1, to: AppTime.calendar.startOfDay(for: endDay))! : endAt)
                input.location = location.isEmpty ? nil : location
                input.description = notes.isEmpty ? nil : notes
                let _: EventItem = try await api.post("/events", input)
            } else if let d = detail {
                var body = fields(onlyChanged: true)
                if scope == "this" { body.removeValue(forKey: "recurrence") }
                guard !body.isEmpty else { dismiss(); return }
                struct R: Decodable { let eventId: String }
                let _: R = try await api.patch("/calendar/events/\(d.ref)", JSONValue.object(body),
                                               query: ["scope": scope ?? nil])
            } else {
                var body = fields(onlyChanged: false)
                body["calendar_id"] = .string(calendarId)
                struct R: Decodable { let eventId: String }
                let _: R = try await api.post("/calendar/events", JSONValue.object(body))
            }
            onSaved()
            dismiss()
        } catch {
            self.error = "Couldn’t save “\(title)”. Check the details, then try again. (\(error.localizedDescription))"
        }
    }

    private func delete(scope: String?) async {
        guard let api, let d = detail else { return }
        do {
            struct R: Decodable { let deleted: String }
            let _: R = try await api.deleting("/calendar/events/\(d.ref)", query: ["scope": scope ?? nil])
            onSaved()
            dismiss()
        } catch {
            self.error = "Couldn’t delete “\(title)”. Try again in a moment. (\(error.localizedDescription))"
        }
    }

    private func checkConflicts() async {
        guard let api else { return }
        try? await Task.sleep(for: .milliseconds(400))
        if Task.isCancelled { return }
        let s = allDay ? AppTime.calendar.startOfDay(for: startDay) : startAt
        let e = allDay ? AppTime.calendar.date(byAdding: .day, value: 1, to: AppTime.calendar.startOfDay(for: endDay))! : endAt
        guard !allDay, e > s else { conflicts = []; return }
        struct C: Decodable { let title: String }
        let list: [C] = (try? await api.get("/calendar/conflicts", query: [
            "start": AppTime.isoWithOffset(s), "end": AppTime.isoWithOffset(e),
            "exclude_ref": detail.map { String($0.ref) }])) ?? []
        conflicts = list.map(\.title)
    }
}
