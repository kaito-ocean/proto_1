import Darwin
import Foundation
import Observation

/// Starts, watches, restarts and stops the Python backend.
///
/// Lifecycle:
/// 1. If a lock file says another app instance already runs a healthy backend, use it
///    (we don't own it, so we never stop it).
/// 2. Otherwise launch our own on a free localhost port with a fresh secret token.
/// 3. Poll /health until ready. Watch for crashes and restart (max 3 times).
/// 4. On quit: SIGTERM, wait up to 5 s for a clean shutdown, SIGKILL only as a last resort.
@MainActor
@Observable
final class BackendManager {
    enum State: Equatable {
        case idle
        case starting(String)
        case ready
        case failed(String)
    }

    private(set) var state: State = .idle
    private(set) var api: APIClient?
    private(set) var ownsProcess = false
    let launch: LaunchConfig
    /// Runs every time a backend becomes ready (first start, restarts, attaching) — e.g. to hand over secrets.
    var onReady: (@MainActor (APIClient) async -> Void)?

    private var process: Process?
    private var stopping = false
    private var restartCount = 0
    private var monitorTask: Task<Void, Never>?
    private let maxRestarts = 3

    init(launch: LaunchConfig = .current()) {
        self.launch = launch
    }

    var logFile: URL { launch.dataDir.appending(path: "logs/backend.log") }

    // MARK: Start

    func start() async {
        if case .starting = state { return }
        stopping = false
        state = .starting("Starting backend…")
        do {
            try FileManager.default.createDirectory(at: launch.dataDir.appending(path: "logs"), withIntermediateDirectories: true)
            if let existing = await attachToExistingInstance() {
                api = existing
                ownsProcess = false
                await onReady?(existing)
                state = .ready
                log("Attached to backend owned by another app instance")
            } else {
                try await launchOwnBackend()
            }
            startMonitoring()
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    func retry() async {
        restartCount = 0
        state = .idle
        await start()
    }

    private func attachToExistingInstance() async -> APIClient? {
        guard let lock = BackendLock.read(in: launch.dataDir) else { return nil }
        guard lock.ownerPid != getpid(), Self.processAlive(lock.ownerPid) else {
            BackendLock.remove(in: launch.dataDir)  // stale lock from a crashed instance
            return nil
        }
        let client = APIClient(baseURL: lock.url, token: lock.token)
        if await Self.isOurBackend(client) { return client }
        return nil
    }

    private func launchOwnBackend() async throws {
        let port = try Self.freePort()
        let token = Self.randomToken()
        let p = Process()
        p.executableURL = launch.executable
        p.arguments = launch.baseArguments
        p.currentDirectoryURL = launch.workingDirectory
        var env = ProcessInfo.processInfo.environment
        env["PROTO_1_PORT"] = String(port)
        env["PROTO_1_HOST"] = "127.0.0.1"
        env["PROTO_1_AUTH_TOKEN"] = token
        env["PROTO_1_DATA_DIR"] = launch.dataDir.path
        env["PROTO_1_PARENT_PID"] = String(getpid())
        env["PROTO_1_DEV"] = launch.isDevelopment ? "1" : "0"
        env["PYTHONUNBUFFERED"] = "1"
        // This app, run with --render-openui, draws Telegram pictures of interactive replies (see Main.swift).
        if let exe = Bundle.main.executablePath { env["PROTO_1_RENDERER"] = exe }
        // The React web app (web/, OpenUI) bundled with the app; in development the backend finds web/dist itself.
        let web = Bundle.main.resourceURL?.appending(path: "web")
        if let web, FileManager.default.fileExists(atPath: web.appending(path: "index.html").path) {
            env["PROTO_1_WEB_DIR"] = web.path
        }
        env.merge(launch.extraEnvironment) { _, new in new }
        p.environment = env

        // Raw stdout/stderr (startup crashes, tracebacks) go to a file, never to a pipe we
        // might forget to drain (a full pipe would freeze the backend).
        let outURL = launch.dataDir.appending(path: "logs/process.log")
        FileManager.default.createFile(atPath: outURL.path, contents: nil)
        let out = try FileHandle(forWritingTo: outURL)
        out.seekToEndOfFile()
        p.standardOutput = out
        p.standardError = out

        p.terminationHandler = { [weak self] proc in
            let status = proc.terminationStatus
            Task { @MainActor in self?.handleExit(of: proc, status: status) }
        }

        guard FileManager.default.isExecutableFile(atPath: launch.executable.path) else {
            throw LaunchError(message: launch.missingExecutableHelp)
        }
        try p.run()
        process = p
        ownsProcess = true
        log("Launched backend pid \(p.processIdentifier) on port \(port)")

        let client = APIClient(baseURL: URL(string: "http://127.0.0.1:\(port)")!, token: token)
        let deadline = Date().addingTimeInterval(launch.isDevelopment ? 90 : 30)
        while Date() < deadline {
            if !p.isRunning {
                throw LaunchError(message: "The backend stopped during startup.\n\(Self.tail(of: outURL))")
            }
            if await Self.isOurBackend(client) {
                api = client
                BackendLock(pid: p.processIdentifier, ownerPid: getpid(), port: port, token: token)
                    .write(in: launch.dataDir)
                await onReady?(client)
                state = .ready
                return
            }
            try await Task.sleep(for: .milliseconds(300))
        }
        p.terminate()
        var hint = ""
        if launch.isDevelopment && launch.workingDirectory?.path.contains("/Desktop/") == true {
            hint = "\n\nIf macOS asked whether proto_1 may access your Desktop folder, click Allow, then Try Again. "
                + "(Development builds read the project from the Desktop; each rebuild asks once.)"
        }
        throw LaunchError(message: "The backend didn't become ready in time.\(hint)\nDetails: \(outURL.path)")
    }

    // MARK: Monitoring & restart

    private func startMonitoring() {
        monitorTask?.cancel()
        monitorTask = Task { [weak self] in
            var failures = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(10))
                guard let self, self.state == .ready, let api = self.api else { continue }
                if await Self.isOurBackend(api) {
                    failures = 0
                    continue
                }
                failures += 1
                guard failures >= 3 else { continue }
                failures = 0
                if self.ownsProcess {
                    self.log("Backend unresponsive; restarting")
                    self.process?.terminate()  // terminationHandler restarts it
                } else {
                    self.log("Shared backend went away; starting our own")
                    self.state = .idle
                    await self.start()
                }
            }
        }
    }

    private func handleExit(of proc: Process, status: Int32) {
        guard proc === process else { return }
        process = nil
        api = nil
        BackendLock.remove(in: launch.dataDir, ifPid: proc.processIdentifier)
        if stopping { return }
        if case .starting = state { return }  // startup loop reports this itself
        restartCount += 1
        guard restartCount <= maxRestarts else {
            state = .failed("The backend keeps stopping unexpectedly (exit code \(status)). Details: \(logFile.path)")
            return
        }
        state = .starting("Backend stopped unexpectedly. Restarting (\(restartCount)/\(maxRestarts))…")
        let delay = restartCount
        Task {
            try? await Task.sleep(for: .seconds(delay))
            self.state = .idle
            await self.start()
        }
    }

    // MARK: Stop

    /// Graceful shutdown. Only stops a backend we started ourselves.
    func stop() async {
        stopping = true
        monitorTask?.cancel()
        guard ownsProcess, let p = process, p.isRunning else { return }
        let pid = p.processIdentifier
        p.terminate()  // SIGTERM -> uvicorn finishes requests, closes DB, exits
        let deadline = Date().addingTimeInterval(5)
        while p.isRunning && Date() < deadline {
            try? await Task.sleep(for: .milliseconds(100))
        }
        if p.isRunning {
            kill(pid, SIGKILL)  // last resort; the backend's own watchdog covers its children
            log("Backend didn't stop in 5 s; force-killed")
        }
        BackendLock.remove(in: launch.dataDir, ifPid: pid)
        process = nil
        api = nil
        state = .idle
    }

    // MARK: Helpers

    /// True only if this is a proto_1 backend that accepts our token.
    private static func isOurBackend(_ client: APIClient) async -> Bool {
        var req = URLRequest(url: client.baseURL.appending(path: "health"))
        req.timeoutInterval = 2
        guard let (data, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let health = try? APIClient.decoder.decode(HealthResponse.self, from: data),
              health.app == "proto_1" else { return false }
        var authed = client.request("GET", "/settings")
        authed.timeoutInterval = 2
        guard let (_, r2) = try? await URLSession.shared.data(for: authed) else { return false }
        return (r2 as? HTTPURLResponse)?.statusCode == 200
    }

    nonisolated static func processAlive(_ pid: Int32) -> Bool {
        kill(pid, 0) == 0 || errno == EPERM
    }

    /// Ask the OS for an unused port by binding to port 0.
    nonisolated static func freePort() throws -> Int {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw LaunchError(message: "Couldn't open a network socket") }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafeMutablePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, len) == 0 && getsockname(fd, $0, &len) == 0
            }
        }
        guard bound else { throw LaunchError(message: "Couldn't find a free local port") }
        return Int(UInt16(bigEndian: addr.sin_port))
    }

    nonisolated static func randomToken() -> String {
        var rng = SystemRandomNumberGenerator()  // cryptographically secure on Apple platforms
        return (0..<32).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &rng)) }.joined()
    }

    nonisolated static func tail(of url: URL, lines: Int = 8) -> String {
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        return text.split(separator: "\n").suffix(lines).joined(separator: "\n")
    }

    private func log(_ message: String) {
        if launch.isDevelopment { print("[BackendManager] \(message)") }
    }
}

struct LaunchError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

// MARK: - Lock file

/// Written by the instance that owns the backend so a second app instance can share it.
/// Contains the token, so it is created with owner-only permissions (0600).
struct BackendLock: Codable {
    var pid: Int32
    var ownerPid: Int32
    var port: Int
    var token: String

    var url: URL { URL(string: "http://127.0.0.1:\(port)")! }

    static func path(in dir: URL) -> URL { dir.appending(path: "backend.lock.json") }

    static func read(in dir: URL) -> BackendLock? {
        guard let data = try? Data(contentsOf: path(in: dir)) else { return nil }
        return try? JSONDecoder().decode(BackendLock.self, from: data)
    }

    func write(in dir: URL) {
        guard let data = try? JSONEncoder().encode(self) else { return }
        FileManager.default.createFile(atPath: Self.path(in: dir).path, contents: data,
                                       attributes: [.posixPermissions: 0o600])
    }

    static func remove(in dir: URL, ifPid pid: Int32? = nil) {
        if let pid, let lock = read(in: dir), lock.pid != pid { return }
        try? FileManager.default.removeItem(at: path(in: dir))
    }
}

// MARK: - Development vs production

struct LaunchConfig: Sendable {
    let isDevelopment: Bool
    let executable: URL
    let baseArguments: [String]
    let workingDirectory: URL?
    let dataDir: URL
    let missingExecutableHelp: String

    var extraEnvironment: [String: String] {
        isDevelopment ? ["PROTO_1_RELOAD": "1"] : [:]
    }

    static func current() -> LaunchConfig {
        let env = ProcessInfo.processInfo.environment
        #if DEBUG
        let useBundled = env["PROTO_1_USE_BUNDLED"] == "1"
        #else
        let useBundled = true
        #endif
        if useBundled, let bundled = Bundle.main.resourceURL?.appending(path: "backend/proto_1-backend"),
           FileManager.default.fileExists(atPath: bundled.path) || !isDebugBuild {
            return production(executable: bundled)
        }
        return development(env: env)
    }

    static var isDebugBuild: Bool {
        #if DEBUG
        true
        #else
        false
        #endif
    }

    /// Release: packaged backend inside the .app, data in Application Support.
    static func production(executable: URL) -> LaunchConfig {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return LaunchConfig(
            isDevelopment: false, executable: executable, baseArguments: [], workingDirectory: nil,
            dataDir: support.appending(path: "sudoAI"),
            missingExecutableHelp: "The app's bundled backend is missing. Please reinstall proto_1.")
    }

    /// Debug: run the backend from the repo with uv and hot reload; data in backend/data.
    static func development(env: [String: String]) -> LaunchConfig {
        // This source file lives at <repo>/macos/Sources/PersonalAssistant/App/BackendManager.swift
        let repo = URL(filePath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let backend = env["PROTO_1_BACKEND_DIR"].map { URL(filePath: $0) } ?? repo.appending(path: "backend")
        // Run the project's virtualenv Python directly (not via `uv run`), so the process we
        // start *is* the server: signals reach it directly and nothing in between can be orphaned.
        let python = backend.appending(path: ".venv/bin/python")
        return LaunchConfig(
            isDevelopment: true, executable: python, baseArguments: ["run_backend.py"],
            workingDirectory: backend, dataDir: backend.appending(path: "data"),
            missingExecutableHelp: "Development backend environment not found at \(python.path). In Terminal run: cd \(backend.path) && uv sync")
    }
}
