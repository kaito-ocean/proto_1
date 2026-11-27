import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

@Test func decodesNotificationsAndSettings() throws {
    let items = try fixture("notifications", as: [AppNotification].self)
    #expect(Set(items.map(\.kind)) == ["task_overdue", "daily_plan"])
    #expect(items.allSatisfy { !$0.read && SidebarItem(rawValue: $0.link ?? "") != nil })  // links open a screen
    let s = try fixture("notification_settings", as: NotificationSettings.self)
    #expect(s.eventMinutesBefore == 15 && s.dailyPlanTime == "00:00")
}

@Test func decodesWeekReport() throws {
    let w = try fixture("week", as: WeekReport.self)
    #expect(w.days.count == 7 && w.minutesByCategory["study"] == 120)
}
