import Foundation

// Mirrors the backend's JSON (snake_case keys are converted automatically by APIClient).

enum Priority: String, Codable, CaseIterable, Identifiable, Sendable {
    case low, medium, high, urgent
    var id: String { rawValue }
    /// "medium" is stored for compatibility and shown as "Normal".
    var label: String { self == .medium ? "Normal" : rawValue.capitalized }
    var rank: Int { Priority.allCases.firstIndex(of: self) ?? 0 }
}

enum TaskStatus: String, Codable, CaseIterable, Identifiable, Sendable {
    case notStarted = "not_started", inProgress = "in_progress", paused, completed
    var id: String { rawValue }
    var label: String {
        switch self {
        case .notStarted: "Not started"
        case .inProgress: "In progress"
        case .paused: "Paused"
        case .completed: "Completed"
        }
    }

    /// Unknown future values read as "Not started" instead of breaking the whole task list.
    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = TaskStatus(rawValue: raw) ?? .notStarted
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
    var timerStartedAt: Date? = nil
    var trackedSeconds: Int? = nil
    var firstStartedAt: Date? = nil
    // To-Do List
    var projectId: Int? = nil
    var project: ProjectRef? = nil
    var tags: [String]? = nil
    var dueHasTime: Bool? = nil        // false: due on a day, no time
    var position: Double? = nil
    var `repeat`: String? = nil        // daily | weekdays | weekly | monthly | yearly
    var repeatEvery: Int? = nil
    var remindMinutes: Int? = nil
    var subtasks: [Subtask]? = nil

    var isRunning: Bool { timerStartedAt != nil }
    var isDone: Bool { status == .completed }
    var isDateOnly: Bool { dueHasTime == false }
    var steps: [Subtask] { subtasks ?? [] }
    var stepsDone: Int { steps.filter(\.done).count }
    var hasTrackedTime: Bool { (trackedSeconds ?? 0) > 0 || timerStartedAt != nil }

    /// Seconds worked, counting the stretch that is running now (from the saved start time).
    func workedSeconds(at now: Date = .now) -> Int {
        (trackedSeconds ?? 0) + max(0, Int(now.timeIntervalSince(timerStartedAt ?? now)))
    }
}

struct ProjectRef: Codable, Hashable, Sendable {
    var id: Int
    var name: String
    var icon: String?
    var color: String?
}

struct Subtask: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var done: Bool
    var position: Double
}

struct TaskStats: Codable, Sendable {
    var trackedSeconds: Int
    var tasksTracked: Int
    var completedWithTime: Int
    var averageSeconds: Int?
    var estimatedMinutesTotal: Int
    var actualMinutesTotal: Int
    var withinEstimate: Int
    var overEstimate: Int
    var completedOnTime: Int
    var completedLate: Int
    var runningTaskId: Int?
}

enum DurationText {
    /// 4500 → "1h 15m", 2700 → "45m", 40 → "40s".
    static func text(seconds: Int) -> String {
        let s = abs(seconds)
        if s < 60 { return "\(s)s" }
        let h = s / 3600, m = (s % 3600) / 60
        return h == 0 ? "\(m)m" : m == 0 ? "\(h)h" : "\(h)h \(m)m"
    }

    /// Running clock "1:05:09" / "05:09".
    static func clock(seconds: Int) -> String {
        let h = seconds / 3600, m = (seconds % 3600) / 60, s = seconds % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%02d:%02d", m, s)
    }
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
    var projectId: Int?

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
        try c.encode(projectId, forKey: .projectId)
    }
    enum CodingKeys: String, CodingKey { case title, description, dueAt, priority, category, status, estimatedMinutes, projectId }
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

struct ActionItem: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var tool: String
    var summary: String
    var status: String  // pending | executed | rejected | failed
    var destructive: Bool
    var messageId: Int?
    var error: String?
}

struct ConversationDetail: Codable, Sendable {
    var id: Int
    var title: String
    var messages: [ChatMessage]
    var actions: [ActionItem]?
}

struct MemoryItem: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var content: String
    var category: String
}

/// One Server-Sent Event from POST /conversations/{id}/messages.
struct ChatEvent: Decodable, Sendable {
    var type: String  // start | thinking | delta | tool | action | done | error
    var content: String?
    var message: String?
    var title: String?
    var userMessageId: Int?
    var assistantMessageId: Int?
    var name: String?    // tool
    var status: String?  // tool: done | error
    var label: String?   // tool: short description of what was looked up
    var action: ActionItem?
}

struct AIStatus: Codable, Sendable {
    var reachable: Bool
    var version: String?
    var model: String
    var modelAvailable: Bool
    var loaded: [String]?    // models Ollama holds in memory right now
    var error: String?
    var idle: Bool?          // off on purpose (idle mode): starts by itself when something needs the AI
    var idleStop: Bool?
    var idleMinutes: Int?
    var idleStopsInSeconds: Int?  // running: when idle mode will quit it if nothing uses it
}

struct OllamaModel: Codable, Identifiable, Hashable, Sendable {
    var name: String
    var sizeBytes: Int?
    var parameterSize: String?
    var chat: Bool?          // false for embedding models (note search), which can't chat
    var id: String { name }
}

struct AISettings: Codable, Equatable, Sendable {
    var ollamaUrl: String
    var model: String
    var temperature: Double
    var maxTokens: Int
    var contextLength: Int
    var think: Bool
    var idleStop: Bool = true      // idle mode: quit Ollama after `idleMinutes` without use; starts when needed
    var idleMinutes: Int = 10
}

struct GeneralSettings: Codable, Equatable, Sendable {
    var userName: String?  // what the assistant calls you; "" clears it
    var timezone: String
    var autoTimezone: Bool?  // nil from an older backend = automatic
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
