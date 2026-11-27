import Foundation
import Testing
@testable import PersonalAssistant

@Test func parsesPythonMicrosecondDates() throws {
    let d = try #require(DateParsing.parse("2026-11-26T20:04:33.920123Z"))
    #expect(abs(d.timeIntervalSince1970 - 1795723473.920) < 0.001)
    #expect(DateParsing.parse("2026-11-26T20:04:33Z") != nil)
    #expect(DateParsing.parse("2026-11-26T20:04:33+00:00") != nil)
}

@Test func decodesTask() throws {
    let json = """
    {"id":1,"title":"Study","description":null,"due_at":"2026-11-27T15:00:00Z","priority":"high",
     "category":null,"status":"not_started","estimated_minutes":120,"course_id":null,
     "created_at":"2026-11-26T20:04:33.920123Z","updated_at":"2026-11-26T20:04:33.920123Z",
     "completed_at":null,"is_overdue":false}
    """
    let t = try APIClient.decoder.decode(TaskItem.self, from: Data(json.utf8))
    #expect(t.priority == .high && t.status == .notStarted && t.estimatedMinutes == 120)
}

@Test func encodesTaskInputWithExplicitNulls() throws {
    let data = try APIClient.encoder.encode(TaskInput(title: "x"))
    let obj = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
    #expect(obj["due_at"] is NSNull)  // lets PATCH clear a due date
    #expect(obj["estimated_minutes"] is NSNull)
}

@Test func markdownBlocks() {
    let md = "# Plan\n\nSome **bold** text\n\n- one\n- two\n\n```swift\nlet x = 1\n```\n1. first"
    let blocks = MarkdownBlock.parse(md)
    #expect(blocks.count == 5)
    #expect(blocks[0] == .heading(1, "Plan"))
    #expect(blocks[3] == .code("swift", "let x = 1"))
}

@Test func freePortAndToken() throws {
    let port = try BackendManager.freePort()
    #expect(port > 1024)
    #expect(BackendManager.randomToken().count == 64)
}

@Test func generalSettingsNameRoundTrip() throws {
    let withNull = #"{"user_name":null,"timezone":"UTC","date_format":"MDY","week_start":"monday"}"#
    var g = try APIClient.decoder.decode(GeneralSettings.self, from: Data(withNull.utf8))
    #expect(g.userName == nil)
    g.userName = "Aru"
    let obj = try #require(JSONSerialization.jsonObject(with: APIClient.encoder.encode(g)) as? [String: Any])
    #expect(obj["user_name"] as? String == "Aru")  // snake_case key the backend expects
}
