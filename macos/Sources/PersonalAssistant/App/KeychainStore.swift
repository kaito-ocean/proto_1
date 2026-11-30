import Foundation
import Security

/// Stores secrets in the macOS Keychain (encrypted, tied to your login).
/// Only the Mac app reads the Keychain; the backend receives the token over its
/// authenticated localhost connection and keeps it in memory only.
enum KeychainStore {
    static let service = "local.sudoai.PersonalAssistant"

    enum Account: String {
        case notionToken = "notion-token"
        case googleClient = "google-oauth-client"          // the imported client JSON (Desktop app client)
        case googleRefreshToken = "google-refresh-token"
        case telegramBotToken = "telegram-bot-token"
        case canvasCredentials = "canvas-credentials"        // {"base_url", "token"} for Canvas LMS
        case youtubeKey = "youtube-api-key"                  // YouTube Data API key for the agent's video search
        case braveKey = "brave-search-api-key"               // optional Brave Search API key for the agent's web search
    }

    /// Whether a secret is saved, without reading it (Settings → Privacy shows only this).
    static func exists(_ account: Account) -> Bool {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account.rawValue,
            kSecReturnAttributes as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        return SecItemCopyMatching(query as CFDictionary, nil) == errSecSuccess
    }

    static func read(_ account: Account) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account.rawValue,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    @discardableResult
    static func save(_ value: String, for account: Account) -> Bool {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account.rawValue,
        ]
        let data = Data(value.utf8)
        let status = SecItemUpdate(base as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var add = base
            add[kSecValueData as String] = data
            add[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
        }
        return status == errSecSuccess
    }

    static func delete(_ account: Account) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account.rawValue,
        ]
        SecItemDelete(query as CFDictionary)
    }
}
