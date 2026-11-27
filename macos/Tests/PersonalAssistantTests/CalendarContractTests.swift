import Foundation
import SwiftUI
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

@Test func decodesGoogleScheduleItems() throws {
    let items = try fixture("google_schedule", as: [ScheduleItem].self)
    let google = items.filter(\.isGoogle)
    #expect(google.count == 3)
    #expect(google.contains { $0.isAllDay && $0.title == "Birthday" })
    #expect(google.first { $0.title == "Spanish" }?.recurring == true)
    #expect(google.allSatisfy { $0.googleRef != nil && $0.calendarName == "Personal" && $0.color?.hasPrefix("#") == true })
}

@Test func decodesCalendarsStatusAndDetails() throws {
    let cals = try fixture("google_calendars", as: [GoogleCalendarItem].self)
    #expect(cals.first?.primary == true && cals.first?.writable == true)
    let st = try fixture("calendar_status", as: CalendarStatus.self)
    #expect(st.connected && st.calendars == 1 && st.syncedAt != nil)
    let rec = try fixture("google_event", as: GoogleEventDetail.self)
    #expect(rec.recurrenceText == "Weekly, 3 times" && rec.recurringEventId != nil)
    let guests = try fixture("google_event_guests", as: GoogleEventDetail.self)
    #expect(guests.attendees.first?.name == "Dr. Who" && guests.location == "Main St")
}

@MainActor
@Test func monthGridIsSixWeeksStartingOnWeekStart() {
    AppTime.apply(timeZone: "UTC", weekStart: "monday", dateFormat: "MDY")
    let days = MonthGrid.gridDays(for: AppTime.calendar.date(from: DateComponents(year: 2026, month: 11, day: 15))!,
                                  calendar: AppTime.calendar)
    #expect(days.count == 42 && AppTime.calendar.component(.weekday, from: days[0]) == 2)
    #expect(DayString.from(days[0]) == "2026-10-26")
    AppTime.apply(timeZone: TimeZone.current.identifier, weekStart: "monday", dateFormat: "MDY")
}

@Test func hexColours() {
    _ = Color(hex: "#4285f4"); _ = Color(hex: nil); _ = Color(hex: "bad")  // never crashes
}

@Test func decodesAvailability() throws {
    let r = try fixture("availability", as: AvailabilityResult.self)
    #expect(r.slots.count == 3 && r.source == "not_connected")
    #expect(r.slots.first?.label == "Monday 09:00–10:30" && r.slots.first?.reasons.first == "within your study hours")
}

@Test func decodesWeekOverview() throws {
    let w = try fixture("week_overview", as: WeekOverview.self)
    #expect(w.calendar.days.count == 7 && w.workload.fits)
    #expect(w.suggestions.map(\.for) == ["Problem set", "Midterm (Finance)"])
    #expect(w.suggestions.allSatisfy { $0.slotStart != nil && $0.suggestedSlot != nil })
    #expect(w.deadlines.first?.course == "Finance")
}

@Test func schedulingPreferencesRoundTrip() throws {
    var p = try fixture("scheduling_prefs", as: SchedulingPreferences.self)
    #expect(p.workingHours.start == "08:00" && p.studyHours.count == 2 && p.confirmBeforeCreating)
    p.defaultCalendarId = nil
    let obj = try #require(JSONSerialization.jsonObject(with: APIClient.encoder.encode(p)) as? [String: Any])
    #expect(obj.keys.contains("default_calendar_id") && obj["default_calendar_id"] is NSNull)  // "Primary" clears it
    #expect((obj["working_hours"] as? [String: String])?["end"] == "22:00")
}
