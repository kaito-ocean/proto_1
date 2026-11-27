import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend (GET/PUT /api/assistant/settings, /api/assistant/desktop_feed).
@Test func decodesAssistantSettings() throws {
    let s = try fixture("assistant_settings", as: AssistantState.self)
    #expect(s.settings.checkinHours == 2.5 && s.settings.morningTime == "07:30" && s.settings.enabled)
    #expect(s.status.checkinsPerDay == 4)
}

@Test func assistantSettingsRoundTripInSnakeCase() throws {
    let s = try fixture("assistant_settings", as: AssistantState.self).settings
    let json = try #require(String(data: APIClient.encoder.encode(s), encoding: .utf8))
    #expect(json.contains("\"checkin_hours\":2.5") && json.contains("\"morning_time\":\"07:30\""))
}

@Test func decodesDesktopFeed() throws {
    let f = try fixture("desktop_feed", as: DesktopFeed.self)
    #expect(f.items.isEmpty)
}
