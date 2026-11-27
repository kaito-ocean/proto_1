import AppKit
import Foundation

/// Starts and stops the local Ollama server (which runs the AI model).
///
/// - Start: opens Ollama.app in the background (like double-clicking it). If the app isn't installed but the
///   `ollama` command is, runs `ollama serve` instead.
/// - Kill: asks Ollama.app to quit (like Quit in its menu-bar menu). If Ollama was started from Terminal with
///   `ollama serve`, stops that process instead.
/// Done from the Mac app on purpose: quitting another app this way needs no extra macOS permission.
@MainActor
enum OllamaControl {
    static let bundleID = "com.electron.ollama"

    /// Only an Ollama on this Mac can be started or stopped from here.
    static func isLocal(_ url: String?) -> Bool {
        guard let host = url.flatMap({ URL(string: $0)?.host }) else { return true }
        return ["127.0.0.1", "localhost", "::1"].contains(host)
    }

    static var appURL: URL? { NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) }

    static var cliPath: String? {
        ["/usr/local/bin/ollama", "/opt/homebrew/bin/ollama", "\(NSHomeDirectory())/.local/bin/ollama"]
            .first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    static var isInstalled: Bool { appURL != nil || cliPath != nil }

    static func start() async throws {
        if let app = appURL {
            let config = NSWorkspace.OpenConfiguration()
            config.activates = false      // stay in sudoAI
            config.addsToRecentItems = false
            _ = try await NSWorkspace.shared.openApplication(at: app, configuration: config)
        } else if let cli = cliPath {
            let p = Process()
            p.executableURL = URL(filePath: cli)
            p.arguments = ["serve"]
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            try p.run()  // keeps running after sudoAI quits (not tied to our lifetime)
        } else {
            throw LaunchError(message: "Ollama isn't installed. Download it from ollama.com/download, open it once, then click Start.")
        }
    }

    static func stop() async {
        for app in NSRunningApplication.runningApplications(withBundleIdentifier: bundleID) {
            app.terminate()
        }
        try? await Task.sleep(for: .seconds(1.5))
        // Started from Terminal (`ollama serve`)? Stop that too.
        for pid in serverPIDs() { kill(pid, SIGTERM) }
    }

    /// PIDs of `ollama serve` processes owned by this user.
    private static func serverPIDs() -> [pid_t] {
        let p = Process()
        p.executableURL = URL(filePath: "/usr/bin/pgrep")
        p.arguments = ["-u", String(getuid()), "-f", "ollama serve"]
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return [] }
        p.waitUntilExit()
        let out = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        return out.split(separator: "\n").compactMap { pid_t($0.trimmingCharacters(in: .whitespaces)) }
    }
}
