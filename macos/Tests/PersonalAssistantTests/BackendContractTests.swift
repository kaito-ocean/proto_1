import Foundation
import Testing
@testable import PersonalAssistant

/// The fixtures are real responses captured from the backend. If the backend's JSON
/// changes in a way the app can't read, these fail.
private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

@Test func decodesSchedule() throws {
    let items = try fixture("schedule", as: [ScheduleItem].self)
    #expect(items.count == 2)
    #expect(items.contains { $0.isClass && $0.location == "B12" })
    #expect(items.allSatisfy { !$0.conflictsWith.isEmpty })  // class and study session overlap
    #expect(try fixture("events", as: [EventItem].self).first?.category == "study")
}

@Test func decodesSchool() throws {
    let courses = try fixture("courses", as: [Course].self)
    #expect(courses.first?.schedule?.first?.start == "09:00")
    let a = try fixture("assignments", as: [Assignment].self)
    #expect(a.first?.courseName == "Accounting 101" && a.first?.materials?.count == 1)
    #expect(try fixture("notes", as: [NoteSummary].self).first?.lecture == "Week 3")
    #expect(try fixture("note", as: Note.self).content.hasPrefix("# Depreciation"))
}

@Test func decodesHabitsAndGoals() throws {
    let habits = try fixture("habits", as: [Habit].self)
    #expect(habits.count == 3)
    #expect(habits.first { $0.name == "Exercise" }?.stats?.doneToday == true)
    #expect(habits.first { $0.name == "Study" }?.targetValue == 120)
    #expect(habits.first { $0.name == "Run" }?.stats?.streakUnit == "weeks")
    #expect(try fixture("habit_logs", as: [HabitLog].self).count == 1)
    #expect(try fixture("completion", as: [DayCompletion].self).count == 7)
    let goal = try #require(try fixture("goals", as: [Goal].self).first)
    #expect(goal.progress == 0.3 && goal.targetDate.flatMap(DayString.date) != nil)
}

@Test func decodesTodaySummary() throws {
    let s = try fixture("today", as: TodaySummary.self)
    #expect(s.schedule.count == 2)
    #expect(s.attention.first?.title == "Email professor")
    #expect(s.assignments.count == 1 && s.habits.count == 3)
    #expect(s.habits.first { $0.name == "Study" }?.asHabit.targetValue == 120)
}

@Test func timelineLanesPlaceOverlapsSideBySide() throws {
    let items = try fixture("schedule", as: [ScheduleItem].self)
    let lanes = TimelineGrid.lanes(for: items)
    #expect(Set(lanes.values.map(\.0)) == [0, 1])
    #expect(lanes.values.allSatisfy { $0.1 == 2 })
}
