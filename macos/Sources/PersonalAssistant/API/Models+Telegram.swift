import Foundation

struct TelegramStatus: Codable, Sendable, Equatable {
    var configured: Bool
    var running: Bool
    var botUsername: String?
    var error: String?
    var paused: Bool
    var enabled: Bool?
    var ownerTelegramId: Int64?
    var ownerOnly: Bool?
}

struct TelegramOwner: Codable, Sendable { var telegramUserId: Int64? }

/// A person who has messaged the bot (from GET /users).
struct AssistantUser: Codable, Sendable, Identifiable, Equatable {
    var id: Int
    var telegramUserId: Int64
    var username: String?
    var displayName: String?
    var role: String
    var isOwner: Bool
    var categories: [String]
    var lastSeenAt: Date?
    var createdAt: Date?
    var request: Request?

    struct Request: Codable, Sendable, Equatable { var firstMessage: String?; var status: String }

    var name: String { displayName ?? username.map { "@\($0)" } ?? String(telegramUserId) }
}

enum TelegramSecrets {
    /// Give the Keychain's bot token to a freshly started backend (no network check, so startup works offline).
    static func handOver(to api: APIClient) async {
        guard let token = KeychainStore.read(.telegramBotToken) else { return }
        struct Body: Encodable { let token: String; let validateToken: Bool }
        let _: TelegramStatus? = try? await api.put("/telegram/token", Body(token: token, validateToken: false))
    }
}

struct PermissionCategory: Codable, Sendable, Identifiable, Hashable { var key: String; var label: String; var id: String { key } }

struct AccessLogEntry: Codable, Sendable, Hashable {
    var telegramUserId: Int64?
    var operation: String
    var permission: String?
    var category: String?
    var allowed: Bool
    var reason: String
    var createdAt: Date
}

struct GuestMessage: Codable, Sendable, Hashable { var role: String; var content: String; var createdAt: Date }

struct TelegramGroup: Codable, Sendable, Identifiable, Equatable {
    var chatId: Int64
    var title: String?
    var status: String
    var record: Bool
    var storedMessages: Int
    var id: Int64 { chatId }
}

struct ApprovedProgram: Codable, Sendable, Identifiable, Equatable {
    var id: Int
    var name: String
    var path: String
    var args: [String]
    var description: String?
    var lastRunAt: Date?
}

struct SharingSettings: Codable, Sendable, Equatable { var schedule: Bool; var scheduleInGroups: Bool?; var scheduleEveryone: Bool? }
