import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend (scratchpad dashboard_fixtures.py → /api/dashboard, /api/dashboard/time),
/// with a course meeting today: it must arrive only as an anonymous "Busy" block.
@Test func decodesDashboard() throws {
    let d = try fixture("dashboard", as: DashboardData.self)
    #expect(d.schedule.contains { $0.title == "Gym" })
    let busy = try #require(d.schedule.first { $0.title == "Busy" })
    #expect(busy.location == nil && busy.courseId == nil && busy.kind == "event")
    #expect(d.priorities.map(\.task.title) == ["Pay rent"] && d.priorities.first?.reason == "Urgent")
    #expect(d.nextAction?.title == "Pay rent" && d.tomorrow.events == 0)
    #expect(d.taskCounts.open == 1 && d.taskCounts.completedToday == 1 && d.taskCounts.completedThisWeek == 1)
    #expect(d.habits.first?.name == "Read" && d.week.days.count == 7)
    let read = try #require(d.habitWeeks.first)
    #expect(read.name == "Read" && read.weekDone == 0 && read.rate4w == nil && !read.atRisk && d.goals.isEmpty)
    #expect(read.weekDays.count == 7 && read.weekDays.contains("today"))
    #expect(d.timeToday.slices.contains { $0.label == "Busy" } && !d.timeToday.slices.contains { $0.kind == "class" })
    #expect(d.focusToday.totalSeconds == 0 && !d.focusToday.timerRunning && d.focusToday.runningTitle == nil)
    #expect(d.insights.source == "rules" && d.insights.items.isEmpty && d.agentActivity.isEmpty)  // nothing made up
    let t = try fixture("dashboard_time", as: TimeBreakdown.self)
    #expect(t.slices.contains { $0.label == "Busy" && $0.kind == "busy" })
    #expect(!t.slices.contains { $0.kind == "class" })
}

/// /api/dashboard/productivity?days=7 from the real backend (same data as above): tracking starts today, so
/// earlier days are unknown (not zero), and the course meeting is only anonymous "Busy" time.
@Test func decodesProductivity() throws {
    let p = try fixture("productivity", as: Productivity.self)
    #expect(p.days == 7 && p.focus.count == 7 && p.tasks.count == 7 && p.workload.count == 7)
    #expect(p.focus.filter(\.tracked).count == 1 && p.focusPreviousSeconds == nil)
    #expect(p.tasks.first?.due == nil && p.tasksCompleted == 1 && p.onTimeRate == nil)
    #expect(p.time.slices.contains { $0.label == "Busy" } && !p.time.slices.contains { $0.kind == "class" })
    #expect(p.time.period == "range")
}
