import Foundation
import Testing
@testable import PersonalAssistant

@Test func parsesMarkdownTables() throws {
    let t = try #require(MarkdownTable("| # | Course | Due |\n|---|:---|---:|\n| 1 | **Finance** | Mon |\n| 2 | Lit |"))
    #expect(t.header == ["#", "Course", "Due"])
    #expect(t.rows == [["1", "**Finance**", "Mon"], ["2", "Lit", ""]])  // short rows padded
    #expect(MarkdownTable("| only a header |") == nil)
}

@MainActor @Test func groupsOneTurnIntoOneReplyWithItsCards() {
    let m = ChatModel()
    m.messages = [
        DisplayMessage(id: "1", role: "user", content: "add a task", turn: 1),
        DisplayMessage(id: "2", role: "assistant", content: "I'll add it.", turn: 1),
        DisplayMessage(id: "3", role: "assistant", content: "Confirm below.", turn: 1),
        DisplayMessage(id: "4", role: "user", content: "thanks", turn: 4),
    ]
    m.actions = [ActionItem(id: 9, tool: "create_task", summary: "Add task", status: "pending", destructive: false,
                            messageId: 1, error: nil)]
    let rows = m.rows
    #expect(rows.count == 3)
    guard case .assistant(let text, let ids) = rows[1].kind else { Issue.record("expected a reply"); return }
    #expect(text == "I'll add it.\n\nConfirm below." && ids == [9])
    m.actions[0].status = "executed"
    #expect(m.action(9)?.status == "executed")  // cards read their status live
}

@Test func termsFromCourseSemesters() {
    #expect(Term("Autumn 2026").label == "Fall 2026")
    #expect(Term("Spring 2027").season == "Spring" && Term("Spring 2027").year == 2027)
    #expect(Term(nil).label == "No term" && Term("Block A").label == "Block A")
    #expect(Term("Fall 2026") < Term("Spring 2027") && Term("Winter 2026") < Term("Fall 2026"))
    #expect(Term(season: "Fall", year: 2026).raw == "Fall 2026")
}

@Test func tasksDecodeNewAndUnknownStatusesAndTrackTime() throws {
    let json = """
    [{"id":1,"title":"A","priority":"medium","status":"paused","created_at":"2026-11-28T10:00:00Z",
      "updated_at":"2026-11-28T10:00:00Z","is_overdue":false,"tracked_seconds":600,"estimated_minutes":15},
     {"id":2,"title":"B","priority":"low","status":"something_new","created_at":"2026-11-28T10:00:00Z",
      "updated_at":"2026-11-28T10:00:00Z","is_overdue":false,"timer_started_at":"2026-11-28T10:00:00Z","tracked_seconds":60}]
    """
    let tasks = try APIClient.decoder.decode([TaskItem].self, from: Data(json.utf8))
    #expect(tasks[0].status == TaskStatus.paused && tasks[1].status == TaskStatus.notStarted)
    #expect(tasks[0].workedSeconds() == 600 && !tasks[0].isRunning)
    let later = try #require(DateParsing.parse("2026-11-28T10:05:00Z"))
    #expect(tasks[1].workedSeconds(at: later) == 360)  // 60 saved + 5 minutes running
    #expect(DurationText.text(seconds: 4500) == "1h 15m" && DurationText.clock(seconds: 3909) == "1:05:09")
}

@Test func quarterTermsFromCanvas() {
    let a = Term("Autumn Quarter 2026"), t = Term("Training Term for All DU Course"), d = Term("Default Term")
    #expect(a.season == "Fall" && a.year == 2026)
    #expect(t.season == nil && d.season == nil)
    let seasons = [a, t, d].filter { $0.season != nil }.sorted(by: >)
    #expect(seasons.first == a)
}

@MainActor @Test func gradeGraphStartsOnTheCurrentQuarter() throws {
    func c(_ id: Int, _ n: Int) -> CourseGradeHistory {
        CourseGradeHistory(courseId: id, course: "C\(id)", points: Array(repeating: GradePoint(
            title: "x", date: .now, dateSource: "due date", percent: 90, runningPercent: 90), count: n))
    }
    let terms = [2: Term("Training Term for All DU Course"), 3: Term("Autumn Quarter 2026"), 9: Term("Default Term"),
                 5: Term("Training Term Daily Enrollment Load")]
    let courses = [c(2, 1), c(3, 31), c(5, 16), c(9, 24)]
    #expect(GradeHistoryCard.defaultTerm(courses, terms) == Term("Autumn Quarter 2026"))
    #expect(GradeHistoryCard.options(courses, terms).first?.label == "Fall 2026")
}
