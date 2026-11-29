import Foundation

struct WeatherPlace: Codable, Sendable, Hashable { var name: String; var latitude: Double; var longitude: Double }

struct WeatherSettings: Codable, Sendable, Equatable {
    var enabled: Bool
    var units: String
    var useDeviceLocation: Bool
    var manual: WeatherPlace?
    var device: WeatherPlace?
    var deviceUpdated: String?
    var inMorning: Bool
    var inEvening: Bool
    var calendarWarnings: Bool
}

struct WeatherReport: Codable, Sendable {
    struct Loc: Codable, Sendable { var name: String; var source: String }
    struct Current: Codable, Sendable {
        var temp: Int; var feels: Int; var condition: String; var symbol: String; var humidity: Int
        var wind: String; var gust: String; var uv: Double?; var high: Int?; var low: Int?; var precipProb: Int?
        var unit: String
    }
    struct HourF: Codable, Sendable, Hashable {
        var time: String; var temp: Int; var feels: Int; var precipProb: Int; var condition: String
        var symbol: String; var wind: String; var windy: Bool
    }
    struct DayF: Codable, Sendable, Hashable {
        var date: String; var high: Int; var low: Int; var condition: String; var symbol: String; var precipProb: Int
    }
    struct Alert: Codable, Sendable, Hashable { var event: String?; var severity: String?; var headline: String?; var ends: String? }
    struct Change: Codable, Sendable, Hashable { var kind: String; var severity: String; var text: String }
    struct Segment: Codable, Sendable, Hashable { var name: String; var temp: String; var condition: String; var symbol: String; var precipProb: Int }
    struct EventNote: Codable, Sendable, Hashable { var event: String; var time: String; var severity: String; var text: String }
    struct Analysis: Codable, Sendable {
        var available: Bool
        var summary: String
        var segments: [Segment]?
        var changes: [Change]?
        var wear: [String]?
        var bring: [String]?
        var events: [EventNote]?
    }

    var enabled: Bool
    var needsLocation: Bool?
    var message: String?
    var stale: Bool?
    var provider: String?
    var units: String?
    var location: Loc?
    var current: Current?
    var hourly: [HourF]?
    var daily: [DayF]?
    var alerts: [Alert]?
    var day: String?
    var analysis: Analysis?
}
