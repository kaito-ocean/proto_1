import Foundation

struct GoogleStatus: Codable, Sendable, Equatable {
    var clientConfigured: Bool
    var clientIdHint: String?
    var connected: Bool
    var needsReauth: Bool
    var pendingKeychainSave: Bool
    var scopes: [String]
    var error: String?
}
