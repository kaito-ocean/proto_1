import Foundation

// Mirrors the backend's JSON (snake_case keys are converted automatically by APIClient).

enum Priority: String, Codable, CaseIterable, Identifiable, Sendable {
    case low, medium, high, urgent
    var id: String { rawValue }
    var label: String { rawValue.capitalized }
    var rank: Int { Priority.allCases.firstIndex(of: self) ?? 0 }
}

enum TaskStatus: String, Codable, CaseIterable, Identifiable, Sendable {
    case notStarted = "not_started", inProgress = "in_progress", completed
    var id: String { rawValue }
    var label: String {
        switch self {
        case .notStarted: "Not started"
        case .inProgress: "In progress"
        case .completed: "Completed"
        }
    }
}

struct TaskItem: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var description: String?
    var dueAt: Date?
    var priority: Priority
    var category: String?
    var status: TaskStatus
    var estimatedMinutes: Int?
    var courseId: Int?
    var createdAt: Date
    var updatedAt: Date
    var completedAt: Date?
    var isOverdue: Bool
}

/// Body for creating/updating a task. Optional fields left nil are sent as null.
struct TaskInput: Encodable, Sendable {
    var title: String
    var description: String?
    var dueAt: Date?
    var priority: Priority = .medium
    var category: String?
    var status: TaskStatus = .notStarted
    var estimatedMinutes: Int?

    // Encode nils explicitly so PATCH can clear a field (e.g. remove a due date).
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(title, forKey: .title)
        try c.encode(description, forKey: .description)
        try c.encode(dueAt, forKey: .dueAt)
        try c.encode(priority, forKey: .priority)
        try c.encode(category, forKey: .category)
        try c.encode(status, forKey: .status)
        try c.encode(estimatedMinutes, forKey: .estimatedMinutes)
    }
    enum CodingKeys: String, CodingKey { case title, description, dueAt, priority, category, status, estimatedMinutes }
}

struct Conversation: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var createdAt: Date
    var updatedAt: Date
}

struct ChatMessage: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var role: String
    var content: String
    var createdAt: Date
}

struct ConversationDetail: Codable, Sendable {
    var id: Int
    var title: String
    var messages: [ChatMessage]
}

/// One Server-Sent Event from POST /conversations/{id}/messages.
struct ChatEvent: Decodable, Sendable {
    var type: String  // start | thinking | delta | done | error
    var content: String?
    var message: String?
    var title: String?
    var userMessageId: Int?
    var assistantMessageId: Int?
}

struct AIStatus: Codable, Sendable {
    var reachable: Bool
    var version: String?
    var model: String
    var modelAvailable: Bool
    var error: String?
}

struct OllamaModel: Codable, Identifiable, Hashable, Sendable {
    var name: String
    var sizeBytes: Int?
    var parameterSize: String?
    var id: String { name }
}

struct AISettings: Codable, Equatable, Sendable {
    var ollamaUrl: String
    var model: String
    var temperature: Double
    var maxTokens: Int
    var contextLength: Int
    var think: Bool
}

struct GeneralSettings: Codable, Equatable, Sendable {
    var timezone: String
    var dateFormat: String
    var weekStart: String
}

struct AllSettings: Codable, Sendable {
    struct Notion: Codable, Sendable { var configured: Bool }
    var ai: AISettings
    var general: GeneralSettings
    var notion: Notion
}

struct HealthResponse: Codable, Sendable {
    var app: String
    var version: String
    var instanceId: String
    var status: String
}
