import Foundation

// MARK: - Autonomous agent (backend: /api/agent)

struct AgentStatus: Codable, Hashable, Sendable {
    var enabled: Bool
    var mode: String
    var state: String            // off | idle | working | waiting
    var counts: [String: Int]
    var active: [AgentTask]
    var pendingApprovals: Int
    var currentPage: CurrentPage?
    var actionsToday: Int
    var nextSchedules: [AgentSchedule]
    var youtube: Bool
    var brave: Bool?
    var workspace: String

    struct CurrentPage: Codable, Hashable, Sendable { var url: String?; var label: String?; var taskId: Int? }
}

struct PlanStep: Codable, Hashable, Sendable { var step: String; var done: Bool }

struct AgentLimits: Codable, Hashable, Sendable {
    var maxPages: Int
    var maxToolCalls: Int
    var maxMinutes: Int
    var pageWindow: Int
    var maxBackground: Int
    var commandTimeout: Int
}

struct AgentTask: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var objective: String
    var kind: String
    var status: String
    var origin: String
    var project: String?
    var plan: [PlanStep]?
    var currentAction: String?
    var toolCalls: Int
    var pagesRead: Int
    var secondsUsed: Int
    var limits: AgentLimits?
    var model: String?
    var result: String?
    var error: String?
    var createdAt: Date
    var startedAt: Date?
    var finishedAt: Date?
    var lastActivityAt: Date?
    var retryOf: Int?
    // detail only
    var steps: [AgentStep]?
    var sources: [AgentSourceRef]?
    var approvals: [AgentApproval]?
    var journal: [JournalEntry]?
    var reportId: Int?
    var noteIds: [Int]?

    var isActive: Bool { ["queued", "running", "waiting_approval", "paused"].contains(status) }
}

struct AgentStep: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var tool: String
    var arguments: [String: JSONValue]?
    var purpose: String?
    var status: String
    var output: String?
    var error: String?
    var startedAt: Date
    var finishedAt: Date?
}

struct AgentSourceRef: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var url: String
    var title: String?
    var kind: String
    var accessedAt: Date
}

struct AgentApproval: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var taskId: Int?
    var taskTitle: String?
    var tool: String
    var category: String
    var categoryLabel: String
    var summary: String
    var status: String
    var createdAt: Date
    var decidedAt: Date?
    var decidedVia: String?
    var result: String?
}

struct SourceLink: Codable, Hashable, Sendable {
    var title: String?
    var url: String?
    var path: String?
    var accessed: String?
    var unverified: Bool?
    var kind: String?
}

struct JournalEntry: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var at: Date
    var category: String
    var taskId: Int?
    var taskTitle: String?
    var action: String
    var purpose: String?
    var outcome: String?
    var sources: [SourceLink]
    var status: String
    var details: String?
    var project: String?
}

struct AgentNote: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var title: String
    var topic: String?
    var category: String?
    var summary: String?
    var createdAt: Date
    var updatedAt: Date
    var project: String?
    var taskId: Int?
    var relatedTopics: [String]
    var linkedNoteIds: [Int]
    var sourceCount: Int
    // detail
    var objective: String?
    var findings: String?
    var sources: [SourceLink]?
    var conclusions: String?
    var followUps: [String]?
    var revisions: Int?
}

struct NoteRevision: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var at: Date
    var by: String
    var snapshot: [String: JSONValue]
}

struct ReportAction: Codable, Hashable, Sendable {
    var at: String?
    var tool: String?
    var purpose: String?
    var status: String?
    var summary: String?
}

struct AgentReport: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var taskId: Int?
    var kind: String
    var title: String
    var createdAt: Date
    var outcome: String?
    var project: String?
    var objective: String?
    var plan: [PlanStep]?
    var actions: [ReportAction]?
    var sources: [SourceLink]?
    var findings: String?
    var errors: [String]?
    var nextSteps: [String]?
}

struct AgentDiscovery: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var topic: String
    var description: String
    var why: String?
    var sources: [SourceLink]
    var relatedTopics: [String]
    var interest: String?
    var score: Int
    var saved: Bool
    var dismissed: Bool
    var createdAt: Date
    var taskId: Int?
    var deeperTaskId: Int?
}

struct AgentMemory: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var content: String
    var category: String
    var importance: Int
    var source: String?
    var useCount: Int
    var lastUsedAt: Date?
    var createdAt: Date
    var updatedAt: Date
}

struct AgentMemoryList: Codable, Sendable {
    var categories: [String: String]
    var items: [AgentMemory]
}

struct AgentSchedule: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var kind: String
    var objective: String?
    var everyMinutes: Int?
    var atTime: String?
    var weekday: Int?
    var respectQuiet: Bool
    var enabled: Bool
    var builtin: Bool
    var nextRunAt: Date?
    var lastRunAt: Date?
    var lastStatus: String?

    var when: String {
        if let m = everyMinutes {
            return m % 60 == 0 ? "Every \(m / 60) h" : "Every \(m) min"
        }
        let days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return (weekday.map { "\(days[$0]) " } ?? "Daily ") + (atTime ?? "")
    }
}

struct AgentSearchResults: Codable, Sendable {
    var journal: [JournalEntry]
    var notes: [AgentNote]
    var reports: [AgentReport]
    var discoveries: [AgentDiscovery]
    var tasks: [AgentTask]
}

// MARK: Settings

struct AgentFolder: Codable, Hashable, Sendable, Identifiable {
    var path: String
    var mode: String  // read | readwrite | restricted
    var id: String { path }
}

struct AgentDiscoverySettings: Codable, Hashable, Sendable {
    var enabled: Bool
    var everyHours: Double
    var interests: [String]
    var threshold: Int
    var lightModel: Bool
    var digest: String
}

struct AgentNotifySettings: Codable, Hashable, Sendable {
    var approvals: Bool
    var discoveries: Bool
    var researchDone: Bool
    var failures: Bool
    var maxPerDay: Int
    var quietStart: String
    var quietEnd: String
    var telegramApprovals: Bool
}

struct AgentRules: Codable, Hashable, Sendable {
    var personalRules: String
    var guidelines: String
    var researchPreferences: String
    var priorities: String
    var restrictions: String
}

struct EffectivePermission: Codable, Hashable, Sendable {
    var label: String
    var level: String
    var read: String
    var write: String
}

struct AgentSettingsData: Codable, Sendable {
    var enabled: Bool
    var mode: String
    var permissions: [String: String]
    var folders: [AgentFolder]
    var workspaceFree: Bool
    var limits: AgentLimits
    var discovery: AgentDiscoverySettings
    var notify: AgentNotifySettings
    var rules: AgentRules
    var allowedCommands: [String]
    var appControl: Bool
    var allowedApps: [String]
    var blockedDomains: [String]
    var briefingInsights: Bool
    // read-only extras
    var categories: [String: String]?
    var effective: [String: EffectivePermission]?
    var blockedCommands: [String]?
    var workspace: String?
}
