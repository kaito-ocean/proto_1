import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend running a scripted agent task (GET /api/agent/...).
@Test func decodesAgentStatusAndTasks() throws {
    let s = try fixture("agent_status", as: AgentStatus.self)
    #expect(s.mode == "assistant" && s.pendingApprovals == 1 && s.nextSchedules.count == 3)
    let tasks = try fixture("agent_tasks", as: [AgentTask].self)
    #expect(tasks.count == 2 && tasks.contains { $0.status == "waiting_approval" })
}

@Test func decodesAgentTaskDetail() throws {
    let t = try fixture("agent_task", as: AgentTask.self)
    #expect(t.status == "completed" && t.kind == "research")
    #expect(t.steps?.first?.tool == "web_search" && t.steps?.first?.purpose == "Find sources")
    #expect(t.plan?.count == 3 && t.sources?.count == 1 && t.reportId != nil && t.noteIds?.count == 1)
    #expect(t.limits?.maxPages == 8 && t.limits?.pageWindow == 3)
    #expect(t.steps?.first(where: { $0.tool == "save_discovery" })?.status == "denied")  // only discovery tasks may save discoveries
}

@Test func decodesAgentRecords() throws {
    let j = try fixture("agent_journal", as: [JournalEntry].self)
    #expect(j.contains { $0.category == "research" && !$0.sources.isEmpty })
    let n = try fixture("agent_note", as: AgentNote.self)
    #expect(n.title == "Agents overview" && n.sources?.first?.url == "https://example.com/a")
    let r = try fixture("agent_report", as: AgentReport.self)
    #expect(r.actions?.first?.tool == "web_search" && r.nextSteps == ["More"])
    let d = try fixture("agent_discoveries", as: [AgentDiscovery].self)
    #expect(d.first?.score == 8 && d.first?.relatedTopics == ["Ollama"])
    let m = try fixture("agent_memory", as: AgentMemoryList.self)
    #expect(m.items.contains { $0.category == "preference" } && lookup(m.categories, "agent_task") == "Previous agent tasks")
    let a = try fixture("agent_approvals", as: [AgentApproval].self)
    #expect(a.first?.category == "deletion" && a.first?.status == "pending")
    let sc = try fixture("agent_schedules", as: [AgentSchedule].self)
    #expect(sc.contains { $0.kind == "discovery" && $0.when == "Every 2 h" })
}

@Test func agentSettingsDecodeAndSnakeCaseKeys() throws {
    let s = try fixture("agent_settings", as: AgentSettingsData.self)
    #expect(s.mode == "assistant" && s.limits.maxToolCalls == 15 && s.discovery.everyHours == 2)
    #expect(s.notify.quietStart == "22:00" && s.folders.first?.mode == "readwrite" && s.workspaceFree)
    // Category keys may arrive converted to camelCase; lookup() finds them either way.
    #expect(lookup(s.effective ?? [:], "file_write")?.write == "ask")
    #expect(lookup(s.effective ?? [:], "personal_data")?.read == "allow")
    #expect(lookup(s.categories ?? [:], "internet") != nil)
    // A patch built from JSONValue keeps snake_case keys.
    let body = JSONValue.object(["permissions": .object(["file_write": .string("allow")])])
    let json = try #require(String(data: APIClient.encoder.encode(body), encoding: .utf8))
    #expect(json.contains("\"file_write\":\"allow\""))
}
