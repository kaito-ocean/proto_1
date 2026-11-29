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
