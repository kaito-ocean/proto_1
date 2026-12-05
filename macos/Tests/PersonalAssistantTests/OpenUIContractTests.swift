import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures from the real backend (scratchpad openui_fixtures.py → POST /api/openui/render and /openui/action):
/// a task card and event card filled with real data, a checklist, buttons, and an unknown task id that is dropped.
@Test func decodesOpenUIRender() throws {
    let r = try fixture("openui_render", as: OpenUIResult.self)
    let tree = try #require(r.tree)
    #expect(r.ok && tree.type == "Stack")
    #expect(tree.children.map(\.type) == ["TextContent", "TaskCard", "EventCard", "Checklist", "Buttons"])
    #expect(tree.children[1].props.task?.title == "Pay rent" && tree.children[1].props.task?.priority == .urgent)
    #expect(tree.children[2].props.event?.title == "Gym")
    #expect(tree.children[3].props.items == ["Shoes", "Towel"])
    let done = try #require(tree.children[4].children.first?.props.action?.first)
    #expect(done.name == "CompleteTask" && done.changesData == true && done.confirm != nil && done.args.taskId != nil)
    let more = try #require(tree.children[4].children.last?.props.action?.first)
    #expect(more.name == "ToAssistant" && more.changesData == false && more.confirm == nil)
    #expect(!r.errors.isEmpty)  // the unknown task id was reported, not drawn
    let a = try fixture("openui_action", as: OpenUIActionResult.self)
    #expect(a.ok && a.summary.contains("2 tasks"))
}

@Test func splitsRepliesAtOpenUIFences() {
    let text = "Here you go:\n```openui-lang\nroot = Stack([])\n```\nAnything else?\n```openui\nroot = Card(["
    let parts = ReplyParts.split(text)
    #expect(parts.count == 4)
    if case .ui(let s, let closed) = parts[1] { #expect(s.contains("root = Stack") && closed) } else { Issue.record("no ui") }
    if case .ui(_, let closed) = parts[3] { #expect(!closed) } else { Issue.record("no open ui") }
    #expect(ReplyParts.plainText(text) == "Here you go:\n\nAnything else?")
    #expect(ReplyParts.split("plain").count == 1 && !ReplyParts.hasUI("plain"))
}

/// Tables and charts from the real backend (same script): column types, rows, series and pie values.
@Test func decodesOpenUITablesAndCharts() throws {
    let r = try fixture("openui_charts", as: OpenUIResult.self)
    let kids = try #require(r.tree?.children)
    #expect(kids.map(\.type) == ["Table", "BarChart", "LineChart", "PieChart"])
    #expect(kids[0].props.columns?.map(\.isNumeric) == [false, true, false])
    #expect(kids[0].props.rows == [["Bus", "35", "$2"], ["Bike", "20", "Free"]])
    #expect(kids[1].props.series?.map(\.name) == ["Focus", "Breaks"] && kids[1].props.variant == "grouped")
    #expect(kids[1].props.series?.first?.values == [2, 3.5, 1] && kids[1].props.yLabel == "Hours")
    #expect(kids[2].props.labels?.count == 4 && kids[2].props.series?.first?.values.last == 8)
    #expect(kids[3].props.values == [6, 2, 4] && kids[3].props.title == "Hours by category")
}

/// GET /api/dashboard insights from the real backend (same script): an overdue-task insight carries task cards.
@Test func decodesInsightWithCards() throws {
    let s = try fixture("insights_ui", as: InsightSet.self)
    let first = try #require(s.items.first)
    #expect(first.kind == "attention" && first.show == "overdue_tasks")
    let cards = try #require(first.ui?.children)
    #expect(!cards.isEmpty && cards.allSatisfy { $0.type == "TaskCard" })
    #expect(cards.contains { $0.props.task?.title == "Renew passport" })
}
