import Foundation

struct GoogleStatus: Codable, Sendable, Equatable {
    var clientConfigured: Bool
    var clientIdHint: String?
    var connected: Bool
    var needsReauth: Bool
    var pendingKeychainSave: Bool
    var scopes: [String]
    var error: String?
}

struct GoogleCalendarItem: Codable, Identifiable, Hashable, Sendable {
    var id: String
    var summary: String
    var color: String?
    var primary: Bool
    var accessRole: String
    var writable: Bool
    var selected: Bool
    var syncedAt: Date?
}

struct CalendarStatus: Codable, Sendable {
    var connected: Bool
    var needsReauth: Bool
    var clientConfigured: Bool
    var syncedAt: Date?
    var error: String?
    var calendars: Int
    var selected: Int
}

struct GoogleAttendee: Codable, Hashable, Sendable {
    var email: String?
    var name: String?
    var response: String?
}

struct GoogleEventDetail: Codable, Identifiable, Sendable {
    var ref: Int
    var calendarId: String
    var calendarName: String?
    var color: String?
    var writable: Bool
    var eventId: String
    var recurringEventId: String?
    var title: String
    var description: String?
    var location: String?
    var startAt: Date
    var endAt: Date
    var allDay: Bool
    var startDate: String?
    var endDate: String?
    var attendees: [GoogleAttendee]
    var organizer: String?
    var transparent: Bool
    var htmlLink: String?
    var recurrence: [String]?
    var recurrenceText: String?
    var id: Int { ref }
}
