import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures were produced by the real backend talking to the fake Canvas (backend/tests/fake_canvas.py).
@Test func decodesCanvasStatus() throws {
    let s = try fixture("canvas_status", as: CanvasStatus.self)
    #expect(s.configured && s.readOnly && s.counts.courses == 3 && s.syncMinutes == 30)
    #expect(s.lastSuccessfulSync?.status == "ok")
    #expect(s.baseUrl == "https://school.instructure.com")
}

@Test func decodesCanvasSyncRun() throws {
    let r = try fixture("canvas_sync", as: CanvasSyncRun.self)
    #expect(r.status == "ok" && r.kind == "incremental")
    #expect(r.deadlineChanges?.first?.name == "Problem Set 3")
}

@Test func canvasCredentialsBodyUsesSnakeCase() throws {
    let data = try APIClient.encoder.encode(CanvasSecrets.Body(baseUrl: "https://x.edu", token: "t", validate: false))
    let json = try #require(String(data: data, encoding: .utf8))
    #expect(json.contains("\"base_url\"") && json.contains("\"validate\":false"))
}
