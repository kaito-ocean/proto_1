import SwiftUI

/// Settings → Telegram: bot token (Keychain), status, who the owner is, and pause.
struct TelegramSettingsSection: View {
    @Environment(\.api) private var api

    @State private var status: TelegramStatus?
    @State private var users: [AssistantUser] = []
    @State private var tokenField = ""
    @State private var ownerField = ""
    @State private var working = false
    @State private var error: String?

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: 6) {
                    StatusDot(ok: status?.running == true && status?.error == nil)
                    Text(statusText).lineLimit(2)
                }
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            HStack {
                SecureField("Bot token", text: $tokenField,
                            prompt: Text(status?.configured == true ? "Paste a new token to replace it" : "Paste the token from @BotFather"))
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                    .frame(minWidth: 260, maxWidth: .infinity)
                    .onSubmit { Task { await saveToken() } }
                Button(working ? "Checking…" : "Save & Test") { Task { await saveToken() } }
                    .disabled(tokenField.trimmingCharacters(in: .whitespaces).isEmpty || working)
                if status?.configured == true {
                    Button("Remove", role: .destructive) { Task { await removeToken() } }
                }
            }
            if status?.configured == true {
                Toggle("Pause for everyone except me", isOn: Binding(
                    get: { status?.paused == true },
                    set: { on in Task { await setPaused(on) } }))
            }
            Text("Create a bot by messaging @BotFather in Telegram (/newbot). The token is saved in your macOS Keychain and given only to the local backend. The bot answers only while your Mac is on and sudoAI is open.")
                .font(.caption).foregroundStyle(.secondary)
        } header: {
            Text("Telegram")
        }
        .task { await load() }

        if status?.configured == true {
            Section {
                LabeledContent("Owner (you)") {
                    Text(ownerText).foregroundStyle(status?.ownerTelegramId == nil ? .orange : .primary)
                }
                let candidates = users.filter { !$0.isOwner }
                if status?.ownerTelegramId == nil && !candidates.isEmpty {
                    ForEach(candidates) { u in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(u.name)
                                Text("Telegram id \(String(u.telegramUserId))").font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("This is me") { Task { await setOwner(u.telegramUserId) } }
                        }
                    }
                }
                HStack {
                    TextField("Telegram user id", text: $ownerField, prompt: Text("Your numeric Telegram id"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                    Button("Set Owner") { Task { await setOwner(Int64(ownerField.trimmingCharacters(in: .whitespaces))) } }
                        .disabled(Int64(ownerField.trimmingCharacters(in: .whitespaces)) == nil)
                    Button("Refresh") { Task { await load() } }
                }
            } header: {
                Text("Telegram owner")
            } footer: {
                Text("The owner is recognised only by the numeric id Telegram attaches to each message, never by name. To find yours: send your bot any message, click Refresh, then click This is me next to your name. Everyone else needs your approval and can only read what you allow.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private var statusText: String {
        guard let s = status else { return "Checking…" }
        if !s.configured { return "Not connected" }
        if let e = s.error { return e }
        let name = s.botUsername.map { "@\($0)" } ?? "your bot"
        return s.running ? "Online as \(name)\(s.paused ? " (paused)" : "")" : "Stopped"
    }

    private var ownerText: String {
        guard let id = status?.ownerTelegramId else { return "Not set: only you can set this, here" }
        let me = users.first { $0.telegramUserId == id }
        return me.map { "\($0.name) · id \(String(id))" } ?? "id \(String(id))"
    }

    private func load() async {
        status = try? await api?.get("/telegram/status")
        users = (try? await api?.get("/users")) ?? []
    }

    private func saveToken() async {
        guard let api else { return }
        let token = tokenField.trimmingCharacters(in: .whitespacesAndNewlines)
        working = true
        defer { working = false }
        do {
            struct Body: Encodable { let token: String; let validateToken: Bool }
            status = try await api.put("/telegram/token", Body(token: token, validateToken: true))
            guard KeychainStore.save(token, for: .telegramBotToken) else {
                error = "Connected, but the token couldn't be saved to the Keychain, so it won't be remembered after restart."
                return
            }
            tokenField = ""
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func removeToken() async {
        do { try await api?.delete("/telegram/token") } catch { self.error = error.localizedDescription }
        KeychainStore.delete(.telegramBotToken)
        await load()
    }

    private func setPaused(_ on: Bool) async {
        struct Body: Encodable { let paused: Bool }
        do { status = try await api?.put("/telegram/pause", Body(paused: on)) } catch { self.error = error.localizedDescription }
    }

    private func setOwner(_ id: Int64?) async {
        guard let api, let id else { return }
        do {
            let _: TelegramOwner = try await api.put("/telegram/owner", TelegramOwner(telegramUserId: id))
            ownerField = ""
            await load()
        } catch { self.error = error.localizedDescription }
    }
}
