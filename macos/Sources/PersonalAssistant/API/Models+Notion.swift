import Foundation

struct NotionStatus: Codable, Sendable {
    var configured: Bool
    var connected: Bool
    var apiVersion: String?
    var botName: String?
    var workspaceName: String?
    var error: String?
}

struct NotionSearchResult: Codable, Identifiable, Hashable, Sendable {
    var id: String
    var object: String  // page | data_source
    var title: String
    var url: String?
    var lastEditedTime: Date?
    var isDatabase: Bool { object == "data_source" }
}

struct NotionPage: Codable, Sendable {
    var id: String
    var title: String
    var url: String?
    var markdown: String
    var truncated: Bool
}

struct NotionField: Codable, Hashable, Sendable, Identifiable {
    var key: String
    var label: String
    var kind: String
    var required: Bool
    var id: String { key }
}

struct NotionPair: Codable, Hashable, Sendable {
    var field: String
    var property: String
}

struct NotionProperty: Codable, Hashable, Sendable, Identifiable {
    var name: String
    var type: String
    var options: [String]
    var id: String { name }
}

struct NotionSchema: Codable, Sendable {
    var id: String
    var title: String
    var properties: [NotionProperty]
    var suggestedList: [NotionPair]?
}

struct NotionMapping: Codable, Identifiable, Sendable {
    var entity: String
    var dataSourceId: String
    var dataSourceName: String?
    var propertyList: [NotionPair]
    var enabled: Bool
    var syncedCount: Int
    var id: String { entity }
}

struct NotionMappingInput: Encodable, Sendable {
    var dataSourceId: String
    var dataSourceName: String?
    var propertyMap: [String: String]  // keys are already snake_case field keys, values are Notion names
    var enabled: Bool

    // Written out explicitly so the field keys are sent exactly as the backend names them.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Key.self)
        try c.encode(dataSourceId, forKey: Key("data_source_id"))
        try c.encode(dataSourceName, forKey: Key("data_source_name"))
        try c.encode(enabled, forKey: Key("enabled"))
        var m = c.nestedContainer(keyedBy: Key.self, forKey: Key("property_map"))
        for (k, v) in propertyMap { try m.encode(v, forKey: Key(k)) }
    }

    struct Key: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }
        init(_ s: String) { stringValue = s }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { nil }
    }
}

struct NotionSyncResult: Codable, Sendable, Identifiable {
    struct Failure: Codable, Sendable, Hashable { var localId: Int; var title: String; var error: String }
    var entity: String
    var created: Int?
    var updated: Int?
    var unchanged: Int?
    var linkedExisting: Int?
    var deletedInNotion: Int?
    var failed: [Failure]?
    var error: String?
    var id: String { entity }

    var summary: String {
        if let error { return error }
        var parts: [String] = []
        if let n = created, n > 0 { parts.append("\(n) created") }
        if let n = updated, n > 0 { parts.append("\(n) updated") }
        if let n = linkedExisting, n > 0 { parts.append("\(n) linked to existing pages") }
        if let n = unchanged, n > 0 { parts.append("\(n) unchanged") }
        if let n = deletedInNotion, n > 0 { parts.append("\(n) deleted in Notion (not re-created)") }
        if let f = failed, !f.isEmpty { parts.append("\(f.count) failed") }
        return parts.isEmpty ? "Nothing to sync" : parts.joined(separator: ", ")
    }
}

enum NotionEntity: String, CaseIterable, Identifiable {
    case courses, tasks, assignments, notes, goals, habits
    var id: String { rawValue }
    var label: String { rawValue.capitalized }
}
