import Foundation
import Testing
@testable import PersonalAssistant

@MainActor
@Test func settingsDriveDatesEverywhere() throws {
    let moment = Date(timeIntervalSince1970: 1795723473)  // 2026-11-26 20:04 UTC = Nov 27 05:04 in Tokyo

    AppTime.apply(timeZone: "Asia/Tokyo", weekStart: "sunday", dateFormat: "DMY")
    #expect(AppTime.date(moment, year: true) == "27 Nov 2026")         // Tokyo date, day first
    #expect(DayString.from(moment) == "2026-11-27")                      // same day the backend uses
    #expect(AppTime.time(moment).contains("5:04") || AppTime.time(moment).contains("05:04"))
    let week = try #require(AppTime.calendar.dateInterval(of: .weekOfYear, for: moment))
    #expect(AppTime.calendar.component(.weekday, from: week.start) == 1)  // weeks start on Sunday

    AppTime.apply(timeZone: "America/Los_Angeles", weekStart: "monday", dateFormat: "YMD")
    #expect(AppTime.date(moment) == "2026-11-26")                         // still the 26th in LA
    #expect(DayString.from(moment) == "2026-11-26")
    let week2 = try #require(AppTime.calendar.dateInterval(of: .weekOfYear, for: moment))
    #expect(AppTime.calendar.component(.weekday, from: week2.start) == 2)  // Monday

    AppTime.apply(timeZone: "UTC", weekStart: "monday", dateFormat: "MDY")
    #expect(AppTime.date(moment, year: true) == "Nov 26, 2026")
    #expect(AppTime.example(.dmy) == "27 Nov 2026 — day first")

    AppTime.apply(timeZone: TimeZone.current.identifier, weekStart: "monday", dateFormat: "MDY")  // restore
}
