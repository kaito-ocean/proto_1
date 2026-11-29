import Foundation

/// A loosely-typed JSON value for request bodies built field by field (e.g. "send only what changed").
enum JSONValue: Encodable, Sendable {
    case string(String), int(Int), double(Double), bool(Bool), array([JSONValue]), object([String: JSONValue]), null

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let v): try c.encode(v)
        case .int(let v): try c.encode(v)
        case .double(let v): try c.encode(v)
        case .bool(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        case .null: try c.encodeNil()
        }
    }
}

extension AppTime {
    /// "2026-11-28T18:00:00-05:00" in the app's time zone (what the backend expects).
    static func isoWithOffset(_ d: Date) -> String {
        let f = ISO8601DateFormatter()
        f.timeZone = timeZone
        f.formatOptions = [.withInternetDateTime]
        return f.string(from: d)
    }
}
