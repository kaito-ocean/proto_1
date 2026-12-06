import Foundation

struct APIError: LocalizedError, Sendable {
    let status: Int
    let message: String
    var errorDescription: String? { message }
}

/// Talks to the local backend. Every request carries the per-launch auth token.
final class APIClient: Sendable {
    let baseURL: URL
    private let token: String
    private let session: URLSession

    /// JavaScript that hands the token to the web app (web/src/lib/session.ts) inside a WKWebView, before its page
    /// loads. The token is never put in a URL.
    var webAppTokenScript: String {
        let quoted = (try? String(data: JSONEncoder().encode(token), encoding: .utf8)) ?? "\"\""
        return "window.__PROTO_1__ = Object.freeze({ token: \(quoted) });"
    }

    init(baseURL: URL, token: String) {
        self.baseURL = baseURL
        self.token = token
        let cfg = URLSessionConfiguration.ephemeral  // no disk cache of personal data
        cfg.timeoutIntervalForRequest = 30
        cfg.timeoutIntervalForResource = 600
        self.session = URLSession(configuration: cfg)
    }

    // MARK: JSON coding

    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        d.dateDecodingStrategy = .custom { decoder in
            let s = try decoder.singleValueContainer().decode(String.self)
            if let date = DateParsing.parse(s) { return date }
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Bad date: \(s)"))
        }
        return d
    }()

    static let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        e.dateEncodingStrategy = .iso8601  // always includes a timezone (Z), which the backend requires
        return e
    }()

    // MARK: Requests

    func get<T: Decodable>(_ path: String, query: [String: String?] = [:]) async throws -> T {
        try await send("GET", path, query: query, body: Optional<Int>.none)
    }

    func post<T: Decodable, B: Encodable>(_ path: String, _ body: B) async throws -> T {
        try await send("POST", path, body: body)
    }

    func patch<T: Decodable, B: Encodable>(_ path: String, _ body: B, query: [String: String?]) async throws -> T {
        try await send("PATCH", path, query: query, body: body)
    }

    /// DELETE that returns a JSON body.
    func deleting<T: Decodable>(_ path: String, query: [String: String?] = [:]) async throws -> T {
        try await send("DELETE", path, query: query, body: Optional<Int>.none)
    }

    func patch<T: Decodable, B: Encodable>(_ path: String, _ body: B) async throws -> T {
        try await send("PATCH", path, body: body)
    }

    func put<T: Decodable, B: Encodable>(_ path: String, _ body: B) async throws -> T {
        try await send("PUT", path, body: body)
    }

    func delete(_ path: String) async throws {
        let (data, resp) = try await perform(request("DELETE", path))
        try check(data, resp)
    }

    /// Turns "connection refused" etc. into a message people understand.
    private func perform(_ req: URLRequest) async throws -> (Data, URLResponse) {
        do {
            return try await session.data(for: req)
        } catch let e as URLError where [.cannotConnectToHost, .networkConnectionLost, .timedOut,
                                          .notConnectedToInternet, .cannotFindHost].contains(e.code) {
            throw APIError(status: 0, message: e.code == .timedOut
                ? "The backend took too long to answer. Try again."
                : "Can't reach the proto_1 backend right now. It may be restarting — try again in a moment.")
        }
    }

    private func send<T: Decodable, B: Encodable>(_ method: String, _ path: String,
                                                    query: [String: String?] = [:], body: B?) async throws -> T {
        var req = request(method, path, query: query)
        if let body {
            req.httpBody = try Self.encoder.encode(body)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, resp) = try await perform(req)
        try check(data, resp)
        return try Self.decoder.decode(T.self, from: data)
    }

    /// Raw bytes (document files, lecture audio).
    func data(_ path: String) async throws -> Data {
        var req = request("GET", path)
        req.timeoutInterval = 300
        let (data, resp) = try await perform(req)
        try check(data, resp)
        return data
    }

    /// Upload a file as the raw request body (study materials, lecture recordings). No size limit from Telegram.
    func upload<T: Decodable>(_ path: String, data: Data, filename: String, query: [String: String?] = [:]) async throws -> T {
        var req = request("POST", path, query: query)
        req.httpBody = data
        req.timeoutInterval = 600
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        req.setValue(filename.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "file",
                     forHTTPHeaderField: "X-Filename")
        let (respData, resp) = try await perform(req)
        try check(respData, resp)
        return try Self.decoder.decode(T.self, from: respData)
    }

    func request(_ method: String, _ path: String, query: [String: String?] = [:]) -> URLRequest {
        var comps = URLComponents(url: baseURL.appending(path: "api" + path), resolvingAgainstBaseURL: false)!
        let items = query.compactMap { k, v in v.map { URLQueryItem(name: k, value: $0) } }
        if !items.isEmpty {
            comps.queryItems = items
            // "+" (e.g. a +05:30 time zone offset) would be read as a space by the server; encode it.
            comps.percentEncodedQuery = comps.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        var req = URLRequest(url: comps.url!)
        req.httpMethod = method
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        return req
    }

    private func check(_ data: Data, _ resp: URLResponse) throws {
        guard let http = resp as? HTTPURLResponse else { return }
        guard (200..<300).contains(http.statusCode) else {
            throw APIError(status: http.statusCode, message: Self.errorMessage(data, status: http.statusCode))
        }
    }

    static func errorMessage(_ data: Data, status: Int) -> String {
        struct Detail: Decodable { let detail: DetailValue }
        enum DetailValue: Decodable {
            case text(String), list([[String: AnyDecodable]])
            init(from d: Decoder) throws {
                let c = try d.singleValueContainer()
                if let s = try? c.decode(String.self) { self = .text(s) } else { self = .list(try c.decode([[String: AnyDecodable]].self)) }
            }
        }
        if let d = try? JSONDecoder().decode(Detail.self, from: data) {
            switch d.detail {
            case .text(let s): return s
            case .list(let items):
                return items.compactMap { $0["msg"]?.string }.joined(separator: "; ")
            }
        }
        return "Request failed (\(status))"
    }

    // MARK: Streaming chat (Server-Sent Events)

    /// Streams chat events. Cancelling the consuming Task closes the connection,
    /// and the backend saves whatever had been generated so far.
    func streamMessage(conversationId: Int, content: String) -> AsyncThrowingStream<ChatEvent, Error> {
        var req = request("POST", "/conversations/\(conversationId)/messages")
        req.httpBody = try? Self.encoder.encode(["content": content])
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.timeoutInterval = 600
        let finalRequest = req
        let session = self.session
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let (bytes, resp) = try await session.bytes(for: finalRequest)
                    if let http = resp as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                        var data = Data()
                        for try await b in bytes { data.append(b) }
                        throw APIError(status: http.statusCode, message: Self.errorMessage(data, status: http.statusCode))
                    }
                    for try await line in bytes.lines where line.hasPrefix("data: ") {
                        let event = try Self.decoder.decode(ChatEvent.self, from: Data(line.dropFirst(6).utf8))
                        continuation.yield(event)
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// Minimal "any JSON value" for reading validation error lists.
struct AnyDecodable: Decodable {
    let string: String?
    init(from d: Decoder) throws {
        string = try? d.singleValueContainer().decode(String.self)
    }
}

enum DateParsing {
    /// Python sends e.g. "2026-11-26T20:04:33.920123Z" (6 fractional digits), which
    /// Foundation's ISO8601 parser doesn't accept, so we trim to milliseconds first.
    static func parse(_ s: String) -> Date? {
        var str = s
        if let dot = str.firstIndex(of: ".") {
            let fracStart = str.index(after: dot)
            let fracEnd = str[fracStart...].firstIndex(where: { !$0.isNumber }) ?? str.endIndex
            let digits = str[fracStart..<fracEnd]
            let ms = String(digits.prefix(3)).padding(toLength: 3, withPad: "0", startingAt: 0)
            str.replaceSubrange(fracStart..<fracEnd, with: ms)
        }
        if str.hasSuffix("+00:00") { str = String(str.dropLast(6)) + "Z" }
        let withFrac = ISO8601DateFormatter()
        withFrac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let plain = ISO8601DateFormatter()
        plain.formatOptions = [.withInternetDateTime]
        return withFrac.date(from: str) ?? plain.date(from: str)
    }
}
