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
