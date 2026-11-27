import Foundation

/// GET /api/canvas/status (never contains the token).
struct CanvasStatus: Codable, Sendable, Equatable {
    struct Counts: Codable, Sendable, Equatable { var courses: Int; var assignments: Int; var events: Int; var syllabuses: Int }

    var configured: Bool
    var baseUrl: String?
    var userName: String?
    var error: String?
    var connected: Bool?
    var syncing: Bool
    var syncMinutes: Int
    var syllabusHours: Int
    var lastSync: CanvasSyncRun?
    var lastSuccessfulSync: CanvasSyncRun?
    var counts: Counts
    var readOnly: Bool
    var schoolMirror: Bool?
    var inSchedule: Bool?
}

struct CanvasSyncRun: Codable, Sendable, Equatable {
    struct DeadlineChange: Codable, Sendable, Equatable { var assignmentId: Int64; var name: String; var from: String?; var to: String? }

    var id: Int?
    var kind: String?
    var trigger: String?
    var status: String
    var startedAt: String?
    var finishedAt: String?
    var courses: Int?
    var assignments: Int?
    var events: Int?
    var syllabuses: Int?
    var requests: Int?
    var error: String?
    var message: String?
    var newAssignments: Int?
    var removedAssignments: Int?
    var deadlineChanges: [DeadlineChange]?
}

enum CanvasSecrets {
    /// Keychain holds {"base_url", "token"} as one item; only the Mac app reads it.
    struct Stored: Codable { var baseUrl: String; var token: String }

    static func load() -> Stored? {
        guard let raw = KeychainStore.read(.canvasCredentials), let data = raw.data(using: .utf8) else { return nil }
        let d = JSONDecoder(); d.keyDecodingStrategy = .convertFromSnakeCase
        return try? d.decode(Stored.self, from: data)
    }

    @discardableResult
    static func save(baseURL: String, token: String) -> Bool {
        let e = JSONEncoder(); e.keyEncodingStrategy = .convertToSnakeCase
        guard let data = try? e.encode(Stored(baseUrl: baseURL, token: token)), let s = String(data: data, encoding: .utf8)
        else { return false }
        return KeychainStore.save(s, for: .canvasCredentials)
    }

    struct Body: Encodable { let baseUrl: String; let token: String; let validate: Bool }

    /// Give the Keychain's Canvas credentials to a freshly started backend (no network check: startup works offline).
    static func handOver(to api: APIClient) async {
        guard let c = load() else { return }
        let _: CanvasStatus? = try? await api.put("/canvas/credentials", Body(baseUrl: c.baseUrl, token: c.token, validate: false))
    }
}
