import Foundation
import Testing
@testable import PersonalAssistant

@Test func decodesGoogleStatus() throws {
    let json = #"{"client_configured":true,"client_id_hint":"1234-a…1234","connected":true,"needs_reauth":false,"pending_keychain_save":true,"scopes":["calendar.events"],"error":null}"#
    let s = try APIClient.decoder.decode(GoogleStatus.self, from: Data(json.utf8))
    #expect(s.connected && s.pendingKeychainSave && s.scopes == ["calendar.events"])
}

@Test func credentialsEncodeSnakeCase() throws {
    let body = GoogleSecrets.Credentials(clientJson: "{}", refreshToken: nil)
    let obj = try #require(JSONSerialization.jsonObject(with: APIClient.encoder.encode(body)) as? [String: Any])
    #expect(obj["client_json"] as? String == "{}")
}
