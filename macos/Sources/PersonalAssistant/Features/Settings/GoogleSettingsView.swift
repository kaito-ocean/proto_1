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
    @State private var checked = false  // the first status check finished (ok or not)

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.connected == true)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing).help(statusText)
                }
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil },
                            onRetry: status == nil ? { Task { await refresh() } } : nil)
            }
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
                        Button("Replace Client File…") { importClient() }
                        Button("Remove Client File…", role: .destructive) { confirmRemove = true }
                    }
                    .fixedSize()
                }
            }
            Text("Connecting opens Google in your browser. proto_1 asks only for: your events, your list of calendars, and free/busy. The access key is kept in your Mac's Keychain. Setup guide: docs/GOOGLE_CALENDAR_SETUP.md.")
                .font(.captionText).foregroundStyle(.secondary)
        } header: {
            Text("Google Calendar")
        }
        .task { await refresh() }
        .confirmationDialog("Disconnect Google Calendar?", isPresented: $confirmDisconnect, titleVisibility: .visible) {
            Button("Disconnect", role: .destructive) { Task { await disconnect() } }
        } message: {
            Text("proto_1's access is revoked at Google and the saved access key is removed. Your Google events are not changed.")
        }
        .confirmationDialog("Remove the Google client file?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove Client File", role: .destructive) { Task { await removeClient() } }
        } message: {
            Text("This also disconnects your account. You can import the file again later.")
        }
    }

    private var statusText: String {
        guard let s = status else { return checked ? "Couldn’t check" : "Checking…" }
        if !s.clientConfigured { return "Not set up — import your OAuth client file" }
        if s.needsReauth { return s.error ?? "Access expired — reconnect" }
        if s.connected { return "Connected" }
        return "Client file imported (\(s.clientIdHint ?? "…")) — not connected"
    }

    private func refresh() async {
        defer { checked = true }
        do {
            status = try await api?.get("/google/status")
            if error?.hasPrefix("Couldn’t check") == true { error = nil }
        } catch {
            self.error = "Couldn’t check the Google Calendar connection. Try again in a moment. (\(error.localizedDescription))"
        }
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
                    error = "The client file is valid, but it couldn’t be saved to your Keychain. Unlock your login keychain, then import the file again."
                    return
                }
                status = st
                error = nil
            } catch {
                self.error = "Couldn’t import that file. Choose the client_secret….json file from Google Cloud Console. (\(error.localizedDescription))"
            }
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
                        error = "Connected, but the access key couldn’t be saved to your Keychain, so you’ll need to reconnect after proto_1 restarts. Unlock your login keychain, then reconnect."
                        return
                    }
                    error = nil
                    events.dataChanged()
                    return
                }
                if st.connected || st.error != nil { return }
            }
            error = "Google didn’t finish connecting within 5 minutes. Click Connect Google Account to try again."
        } catch {
            if !(error is CancellationError) {
                self.error = "Couldn’t connect your Google account. Try again in a moment. (\(error.localizedDescription))"
            }
        }
    }

    private func disconnect() async {
        do {
            status = try await api?.post("/google/disconnect", [String: String]())
            KeychainStore.delete(.googleRefreshToken)
            events.dataChanged()
        } catch { self.error = "Couldn’t disconnect Google Calendar. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func removeClient() async {
        do {
            try await api?.delete("/google/client")
            KeychainStore.delete(.googleRefreshToken)
            KeychainStore.delete(.googleClient)
            await refresh()
            events.dataChanged()
        } catch { self.error = "Couldn’t remove the client file. Try again in a moment. (\(error.localizedDescription))" }
    }
}
