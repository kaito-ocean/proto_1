import Foundation

struct TelegramStatus: Codable, Sendable, Equatable {
    var configured: Bool
    var running: Bool
    var botUsername: String?
    var error: String?
    var paused: Bool
    var ownerTelegramId: Int64?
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
