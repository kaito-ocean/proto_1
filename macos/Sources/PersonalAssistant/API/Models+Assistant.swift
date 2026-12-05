import Foundation

/// Settings → Daily Assistant (GET/PUT /api/assistant/settings).
struct AssistantSettings: Codable, Sendable, Equatable {
    var enabled: Bool
    var morningOn: Bool
    var morningTime: String
    var eveningOn: Bool
    var eveningTime: String
    var checkinOn: Bool
    var checkinHours: Double
    var checkinStart: String
    var checkinEnd: String
    var quietStart: String
    var quietEnd: String
    var maxPerDay: Int
    var nudgeStudy: Bool
    var nudgeCanvas: Bool
    var nudgeConflict: Bool
    var deadlineHours: Int
    var telegram: Bool
    var telegramPictures: Bool = true
    var desktop: Bool
}

struct AssistantStatus: Codable, Sendable, Equatable {
    var nextMorning: String?
    var nextEvening: String?
    var nextCheckin: String?
    var checkinsPerDay: Int
    var sentToday: Int
    var paused: [String: String]
    var quietNow: Bool
}

struct AssistantState: Codable, Sendable, Equatable {
    var settings: AssistantSettings
    var status: AssistantStatus
}

struct AssistantMessage: Codable, Sendable { var title: String?; var body: String? }

struct DesktopFeed: Codable, Sendable {
    struct Item: Codable, Sendable { var id: Int; var title: String; var body: String }
    var items: [Item]
    var lastId: Int
}
