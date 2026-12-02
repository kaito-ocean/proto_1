import Foundation

// MARK: - Video library (backend: /api/videos)

struct SavedVideo: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var url: String
    var platform: String
    var title: String
    var channel: String?
    var channelUrl: String?
    var description: String?
    var hasThumbnail: Bool
    var metadataStatus: String      // ok | unavailable | private
    var categoryId: Int?
    var topic: String
    var subtopic: String?
    var classifiedBy: String?       // ai | fallback | user
    var watched: Bool
    var watchedAt: Date?
    var addedAt: Date
    var addedVia: String            // app | chat | telegram

    var topicLabel: String { subtopic.map { "\(topic) → \($0)" } ?? topic }
}

struct VideoSubtopic: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var createdBy: String
    var count: Int
}

struct VideoTopic: Codable, Identifiable, Hashable, Sendable {
    var id: Int
    var name: String
    var createdBy: String
    var count: Int
    var unwatched: Int
    var subtopics: [VideoSubtopic]
}

struct SaveVideoResult: Codable, Sendable {
    var video: SavedVideo
    var created: Bool
    var label: String
    var note: String?
    var message: String
}
