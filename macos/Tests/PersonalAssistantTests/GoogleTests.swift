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

@Test func plusSignInQueryIsEncoded() {
    let c = APIClient(baseURL: URL(string: "http://127.0.0.1:1")!, token: "t")
    let req = c.request("GET", "/calendar/conflicts", query: ["start": "2026-11-28T18:00:00+05:30"])
    #expect(req.url!.absoluteString.contains("%2B05:30"))
}

@MainActor
@Test func isoWithOffsetUsesAppTimeZone() {
    AppTime.apply(timeZone: "Asia/Kolkata", weekStart: "monday", dateFormat: "MDY")
    let d = Date(timeIntervalSince1970: 1795723473)  // 2026-11-26 20:04:33 UTC
    #expect(AppTime.isoWithOffset(d) == "2026-11-27T01:34:33+05:30")
    AppTime.apply(timeZone: TimeZone.current.identifier, weekStart: "monday", dateFormat: "MDY")
}

@Test func jsonValueEncodesOnlyGivenFields() throws {
    let body = JSONValue.object(["start_date": .string("2026-12-01"), "reminder_minutes": .array([.int(30)]),
                                 "all_day": .bool(true)])
    let obj = try #require(JSONSerialization.jsonObject(with: APIClient.encoder.encode(body)) as? [String: Any])
    #expect(obj.keys.sorted() == ["all_day", "reminder_minutes", "start_date"])
    #expect((obj["reminder_minutes"] as? [Int]) == [30])
}
