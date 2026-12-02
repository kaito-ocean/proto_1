import Foundation
import Testing
@testable import PersonalAssistant

private func fixture<T: Decodable>(_ name: String, as: T.Type) throws -> T {
    let url = try #require(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
    return try APIClient.decoder.decode(T.self, from: Data(contentsOf: url))
}

/// Fixtures come from the real backend (POST/GET /api/videos, GET /api/videos/categories).
@Test func decodesVideoLibrary() throws {
    let saved = try fixture("video_save", as: SaveVideoResult.self)
    #expect(saved.created && saved.label == "Technology → AI" && saved.video.url.hasSuffix("?si=x"))
    #expect(saved.video.hasThumbnail && saved.video.channel == "Explainer Channel")
    let list = try fixture("videos", as: [SavedVideo].self)
    #expect(list.count == 2 && list.contains { $0.watched && $0.topicLabel == "Technology → AI" })
    #expect(list.contains { $0.topic == "History" && $0.subtopic == nil && !$0.watched })
    let cats = try fixture("video_categories", as: [VideoTopic].self)
    #expect(cats.last?.name == "Other" && cats.first(where: { $0.name == "Technology" })?.subtopics.first?.name == "AI")
}
