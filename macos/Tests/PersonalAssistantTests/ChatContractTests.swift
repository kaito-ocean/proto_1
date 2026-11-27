import Foundation
import Testing
@testable import PersonalAssistant

private func data(_ name: String, _ ext: String) throws -> Data {
    try Data(contentsOf: #require(Bundle.module.url(forResource: name, withExtension: ext, subdirectory: "Fixtures")))
}

@Test func decodesStreamEvents() throws {
    let lines = String(decoding: try data("chat_stream", "txt"), as: UTF8.self).split(separator: "\n").filter { $0.hasPrefix("data: ") }
    let events = try lines.map { try APIClient.decoder.decode(ChatEvent.self, from: Data($0.dropFirst(6).utf8)) }
    #expect(events.map(\.type) == ["start", "tool", "action", "action", "delta", "done"])
    #expect(events[1].label == "get tasks (1 tasks)" && events[1].status == "done")
    let delete = try #require(events[2].action)
    #expect(delete.destructive && delete.status == "pending" && delete.messageId == 1)
    #expect(delete.summary == "Delete task “Old essay” permanently")
}

@MainActor
@Test func actionsAttachToTheirTurn() throws {
    let detail = try APIClient.decoder.decode(ConversationDetail.self, from: data("conversation", "json"))
    #expect(detail.actions?.map(\.status) == ["pending", "executed"])
    let model = ChatModel()
    model.api = nil
    var turn: Int?
    model.messages = detail.messages.map { m in
        if m.role == "user" { turn = m.id }
        return DisplayMessage(id: "\(m.id)", role: m.role, content: m.content, turn: turn)
    }
    model.actions = detail.actions ?? []
    // Cards appear after the assistant reply of the first turn, not after the user message or the second turn.
    #expect(model.actions(after: 0).isEmpty)
    #expect(model.actions(after: 1).map(\.id) == [1, 2])
    #expect(model.actions(after: 2).isEmpty && model.actions(after: 3).isEmpty)
    #expect(try APIClient.decoder.decode([MemoryItem].self, from: data("memories", "json")).isEmpty)
}
