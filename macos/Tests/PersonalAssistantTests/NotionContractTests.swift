import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

@Test func decodesNotionResponses() throws {
    let status = try fixture("notion_status", as: NotionStatus.self)
    #expect(status.connected && status.workspaceName == "My Workspace" && status.apiVersion == "2025-09-03")
    let search = try fixture("notion_search", as: [NotionSearchResult].self)
    #expect(search.contains { $0.isDatabase && $0.title == "Tasks" })
    #expect(try fixture("notion_page", as: NotionPage.self).markdown.contains("## Depreciation"))
    let fields = try fixture("notion_fields", as: [String: [NotionField]].self)
    #expect(fields["tasks"]?.first { $0.required }?.key == "title")
    #expect(fields["tasks"]?.contains { $0.key == "due_at" } == true)  // values are not rewritten
}

@Test func mappingKeysSurviveDecoding() throws {
    let schema = try fixture("notion_schema", as: NotionSchema.self)
    #expect(schema.properties.first { $0.name == "Status" }?.options == ["Not started", "In progress", "Done"])
    #expect(schema.suggestedList?.contains(NotionPair(field: "due_at", property: "Due")) == true)
    let m = try #require(try fixture("notion_mappings", as: [NotionMapping].self).first)
    #expect(m.propertyList.contains(NotionPair(field: "estimated_minutes", property: "Estimate")))
    #expect(m.syncedCount == 0)
}

@Test func decodesSyncResults() throws {
    let one = try fixture("notion_sync", as: NotionSyncResult.self)
    #expect(one.created == 1 && one.summary == "1 created")
    let all = try fixture("notion_sync_all", as: [NotionSyncResult].self)
    #expect(all.first?.summary == "1 unchanged")
}

@Test func mappingInputEncodesFieldKeysVerbatim() throws {
    let input = NotionMappingInput(dataSourceId: "abc", dataSourceName: "Tasks",
                                   propertyMap: ["due_at": "Due Date", "title": "Name"], enabled: true)
    let obj = try #require(JSONSerialization.jsonObject(with: APIClient.encoder.encode(input)) as? [String: Any])
    #expect(obj["data_source_id"] as? String == "abc")
    #expect((obj["property_map"] as? [String: String]) == ["due_at": "Due Date", "title": "Name"])
}
