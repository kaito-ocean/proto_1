import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Settings → Google Calendar: import the OAuth client file, connect/disconnect the account.
/// The client file and refresh token go into the Keychain; the backend only ever holds them in memory.
struct GoogleSettingsSection: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var status: GoogleStatus?
    @State private var working: String?
    @State private var error: String?
    @State private var confirmDisconnect = false
    @State private var confirmRemove = false

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.connected == true)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing)
                }
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            HStack {
                if status?.clientConfigured != true {
                    Button("Import Client File…") { importClient() }
                } else {
                    if status?.connected == true {
                        Button("Disconnect…", role: .destructive) { confirmDisconnect = true }
                    } else {
                        Button(working == "connect" ? "Waiting for Google…" : (status?.needsReauth == true ? "Reconnect Google Account" : "Connect Google Account")) {
                            Task { await connect() }
                        }
                        .disabled(working != nil)
                    }
                    Spacer()
                    Menu("Client File") {
                        Button("Replace…") { importClient() }
                        Button("Remove…", role: .destructive) { confirmRemove = true }
                    }
                    .fixedSize()
                }
            }
            Text("Connecting opens Google in your browser. sudoAI asks only for: your events, your list of calendars, and free/busy. The access key is kept in your Mac's Keychain. Setup guide: docs/GOOGLE_CALENDAR_SETUP.md.")
                .font(.caption).foregroundStyle(.secondary)
        } header: {
            Text("Google Calendar")
        }
        .task { await refresh() }
        .confirmationDialog("Disconnect Google Calendar?", isPresented: $confirmDisconnect) {
            Button("Disconnect", role: .destructive) { Task { await disconnect() } }
        } message: {
            Text("sudoAI's access is revoked at Google and the saved access key is removed. Your Google events are not changed.")
        }
        .confirmationDialog("Remove the Google client file?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) { Task { await removeClient() } }
        } message: {
            Text("This also disconnects your account. You can import the file again later.")
        }
    }

    private var statusText: String {
        guard let s = status else { return "Checking…" }
        if !s.clientConfigured { return "Not set up — import your OAuth client file" }
        if s.needsReauth { return s.error ?? "Access expired — reconnect" }
        if s.connected { return "Connected" }
        return "Client file imported (\(s.clientIdHint ?? "…")) — not connected"
    }

    private func refresh() async {
        status = try? await api?.get("/google/status")
    }

    private func importClient() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.allowsMultipleSelection = false
        panel.message = "Choose the OAuth client file you downloaded from Google Cloud Console (client_secret_….json)"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task {
            do {
                let json = try String(contentsOf: url, encoding: .utf8)
                let st: GoogleStatus = try await api!.put("/google/client", ["client_json": json])  // validated first
                guard KeychainStore.save(json, for: .googleClient) else {
                    error = "The file is valid but couldn't be saved to the Keychain."
                    return
                }
                status = st
                error = nil
            } catch { self.error = error.localizedDescription }
        }
    }

    private func connect() async {
        guard let api else { return }
        working = "connect"
        defer { working = nil }
        do {
            struct Start: Decodable { let authUrl: String }
            let start: Start = try await api.post("/google/connect", [String: String]())
            guard let url = URL(string: start.authUrl) else { return }
            NSWorkspace.shared.open(url)
            // Wait (up to 5 minutes) for the browser round-trip to finish.
            for _ in 0..<300 {
                try await Task.sleep(for: .seconds(1))
                let st: GoogleStatus = try await api.get("/google/status")
                status = st
                if st.pendingKeychainSave {
                    struct Claim: Decodable { let refreshToken: String }
                    let claim: Claim = try await api.post("/google/claim", [String: String]())
                    guard KeychainStore.save(claim.refreshToken, for: .googleRefreshToken) else {
                        error = "Connected, but the access key couldn't be saved to the Keychain; you'd need to reconnect after restarting."
                        return
                    }
                    error = nil
                    events.dataChanged()
                    return
                }
                if st.connected || st.error != nil { return }
            }
        } catch { self.error = error.localizedDescription }
    }

    private func disconnect() async {
        do {
            status = try await api?.post("/google/disconnect", [String: String]())
            KeychainStore.delete(.googleRefreshToken)
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
    }

    private func removeClient() async {
        do {
            try await api?.delete("/google/client")
            KeychainStore.delete(.googleRefreshToken)
            KeychainStore.delete(.googleClient)
            await refresh()
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
    }
}
