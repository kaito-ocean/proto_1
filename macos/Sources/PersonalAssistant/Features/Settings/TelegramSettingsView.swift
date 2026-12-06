import SwiftUI

/// Settings → Telegram: bot token (Keychain), status, who the owner is, and pause.
struct TelegramSettingsSection: View {
    @Environment(\.api) private var api

    @State private var status: TelegramStatus?
    @State private var users: [AssistantUser] = []
    @State private var groups: [TelegramGroup] = []
    @State private var sharing: SharingSettings?
    @State private var tokenField = ""
    @State private var ownerField = ""
    @State private var working = false
    @State private var error: String?
    @State private var confirmRemove = false
    @State private var leaving: TelegramGroup?
    @State private var checked = false  // the first load finished (ok or not)
    @State private var loadError: String?

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.running == true && status?.error == nil)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing).help(statusText)
                }
            }
            if let loadError { ErrorBanner(message: loadError, onRetry: { Task { await load() } }) }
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
            }
            if status?.configured == true {
                HStack {
                    if status?.enabled == false {
                        Button("Connect") { Task { await setEnabled(true) } }
                    } else {
                        Button("Disconnect") { Task { await setEnabled(false) } }
                            .help("Stop the bot but keep the token. The assistant in this app keeps working.")
                    }
                    Spacer()
                    Button("Remove…", role: .destructive) { confirmRemove = true }
                }
            }
            if status?.configured == true {
                Toggle("Only talk to me", isOn: Binding(
                    get: { status?.ownerOnly == true },
                    set: { on in Task { await setOwnerOnly(on) } }))
                    .help("The bot answers only you, in your private chat. It leaves every group and ignores everyone else. Briefings and check-ins still come to you.")
                if status?.ownerOnly == true {
                    Text("Private mode: only you can use the bot. Groups are left automatically and other people get no reply. Tip: in @BotFather send /setjoingroups → Disable so nobody can add it to a group.")
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Toggle("Approved people can see my schedule", isOn: Binding(
                    get: { sharing?.schedule == true },
                    set: { on in Task { await setSharing(on) } }))
                    .help("Event titles, times and places, in private chats with the bot.")
                    .disabled(status?.ownerOnly == true)
                if sharing?.schedule == true {
                    Toggle("Also answer schedule questions in group chats", isOn: Binding(
                        get: { sharing?.scheduleInGroups == true },
                        set: { on in Task { await setSharing(true, inGroups: on) } }))
                        .padding(.leading, Space.xl)
                        .help("Everyone in the group sees the answer, including event details. Off: groups only get free/busy times.")
                    Toggle("Also people I haven't approved", isOn: Binding(
                        get: { sharing?.scheduleEveryone == true },
                        set: { on in Task { await setSharing(true, everyone: on) } }))
                        .padding(.leading, Space.xl)
                        .help("Anyone who messages the bot (except blocked people) can ask about your schedule, without your approval. They get nothing else.")
                }
                Toggle("Pause for everyone except me", isOn: Binding(
                    get: { status?.paused == true },
                    set: { on in Task { await setPaused(on) } }))
            }
            Text("Create a bot by messaging @BotFather in Telegram (/newbot). The token is saved in your macOS Keychain and given only to the local backend. The bot answers only while your Mac is on and proto_1 is open.")
                .font(.captionText).foregroundStyle(.secondary)
        } header: {
            Text("Telegram")
        }
        .task { await load() }
        .confirmationDialog("Remove the Telegram bot token?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove Token", role: .destructive) { Task { await removeToken() } }
        } message: { Text("The bot stops answering until you add a token again. People, groups and settings are kept.") }
        .confirmDelete($leaving, title: { "Leave “\($0.title ?? "the group")”?" },
                       message: "The bot leaves the group and its kept messages are deleted. This can’t be undone.",
                       action: "Leave Group") { g in
            Task { await groupAction(g, allow: false) }
        }

        if status?.configured == true {
            Section {
                LabeledContent("Owner (you)") {
                    if status?.ownerTelegramId == nil {
                        Label(ownerText, systemImage: "exclamationmark.triangle").foregroundStyle(Theme.warning)
                    } else {
                        Text(ownerText)
                    }
                }
                let candidates = users.filter { !$0.isOwner }
                if status?.ownerTelegramId == nil && !candidates.isEmpty {
                    ForEach(candidates) { u in
                        HStack {
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Text(u.name)
                                Text("Telegram id \(String(u.telegramUserId))").font(.captionText).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("This Is Me") { Task { await setOwner(u.telegramUserId) } }
                                .accessibilityLabel("This is me: \(u.name)")
                        }
                    }
                }
                HStack {
                    TextField("Your Telegram user id", text: $ownerField, prompt: Text("e.g. 123456789"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                    Button("Set Owner") { Task { await setOwner(Int64(ownerField.trimmingCharacters(in: .whitespaces))) } }
                        .disabled(Int64(ownerField.trimmingCharacters(in: .whitespaces)) == nil)
                    Button("Refresh") { Task { await load() } }
                }
            } header: {
                Text("Telegram owner")
            } footer: {
                Text("The owner is recognised only by the numeric id Telegram attaches to each message, never by name. To find yours: send your bot any message, click Refresh, then click This Is Me next to your name. Everyone else needs your approval and can only read what you allow.")
                    .font(.captionText).foregroundStyle(.secondary)
            }
            Section {
                if groups.isEmpty && checked && loadError == nil {
                    Text("Not in any groups yet.").foregroundStyle(.secondary)
                }
                ForEach(groups) { g in
                    let title = g.title ?? "Group"
                    HStack {
                        Image(systemName: "person.3").foregroundStyle(g.status == "allowed" ? Theme.success : Theme.warning)
                            .accessibilityHidden(true)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(title)
                            Text(g.status == "allowed"
                                 ? "Answers @mentions" + (g.record ? " · " + String(AttributedString(localized: "^[\(g.storedMessages) message](inflect: true) kept for summaries").characters) : "")
                                 : "Waiting for you to allow it")
                                .font(.captionText).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if g.status != "allowed" {
                            Button("Allow") { Task { await groupAction(g, allow: true) } }
                                .accessibilityLabel("Allow \(title)")
                        }
                        Button("Leave…", role: .destructive) { leaving = g }
                            .accessibilityLabel("Leave \(title)…")
                        if g.status == "allowed" {
                            Toggle("Summaries", isOn: Binding(get: { g.record },
                                                              set: { on in Task { await setRecord(g, on) } }))
                                .toggleStyle(.trailingSwitch).fixedSize()
                                .accessibilityLabel("Summaries for \(title)")
                                .help("Keep this group's messages for 30 days so you can ask for summaries. Turning it off deletes them.")
                        }
                    }
                }
            } header: {
                Text("Telegram groups")
            } footer: {
                Text("Add your bot to a group, then mention it (@\(status?.botUsername ?? "yourbot") question) or reply to one of its messages. It answers by name. Groups you add it to are allowed automatically; groups added by others wait for you. In groups the bot never uses your private data: only general answers and free/busy times, and it can't change anything. With Summaries on, the group's messages are kept 30 days (the group is told) and you can ask in a private chat: “summarise Study group today”. For the bot to see all group messages, open @BotFather → /setprivacy → choose your bot → Disable.")
                    .font(.captionText).foregroundStyle(.secondary)
            }
        }
    }

    private var statusText: String {
        guard let s = status else { return checked ? "Couldn’t check" : "Checking…" }
        if !s.configured { return "Not connected" }
        if s.enabled == false { return "Disconnected (token kept). Click Connect to turn it back on." }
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
        guard let api else { return }
        defer { checked = true }
        do {
            status = try await api.get("/telegram/status")
            users = try await api.get("/users")
            groups = try await api.get("/telegram/groups")
            sharing = try await api.get("/telegram/sharing")
            loadError = nil
        } catch {
            loadError = "Couldn’t load the Telegram settings. Try again in a moment. (\(error.localizedDescription))"
        }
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
                error = "Connected, but the token couldn’t be saved to your Keychain, so it’ll be forgotten when proto_1 restarts. Unlock your login keychain, then click Save & Test again."
                return
            }
            tokenField = ""
            error = nil
        } catch {
            self.error = "Couldn’t connect with that token. Check it in @BotFather, then click Save & Test again. (\(error.localizedDescription))"
        }
    }

    private func removeToken() async {
        do {
            try await api?.delete("/telegram/token")
            KeychainStore.delete(.telegramBotToken)  // only after the backend let go of it, so both stay in step
        } catch { fail("Couldn’t remove the bot token.", error) }
        await load()
    }

    private func setPaused(_ on: Bool) async {
        struct Body: Encodable { let paused: Bool }
        do { status = try await api?.put("/telegram/pause", Body(paused: on)) }
        catch { fail("Couldn’t \(on ? "pause" : "resume") the bot.", error) }
    }

    private func setOwnerOnly(_ on: Bool) async {
        struct Body: Encodable { let ownerOnly: Bool }
        do { status = try await api?.put("/telegram/owner-only", Body(ownerOnly: on)); await load() }
        catch { fail("Couldn’t change “Only talk to me”.", error) }
    }

    private func setEnabled(_ on: Bool) async {
        struct Body: Encodable { let enabled: Bool }
        do { status = try await api?.put("/telegram/enabled", Body(enabled: on)) }
        catch { fail("Couldn’t \(on ? "connect" : "disconnect") the bot.", error) }
    }

    private func setSharing(_ on: Bool, inGroups: Bool? = nil, everyone: Bool? = nil) async {
        let body = SharingSettings(schedule: on,
                                   scheduleInGroups: inGroups ?? (on ? sharing?.scheduleInGroups : false),
                                   scheduleEveryone: everyone ?? (on ? sharing?.scheduleEveryone : false))
        do { sharing = try await api?.put("/telegram/sharing", body) }
        catch { fail("Couldn’t change who can see your schedule.", error) }
    }

    private func setRecord(_ g: TelegramGroup, _ on: Bool) async {
        struct Body: Encodable { let record: Bool }
        do { groups = try await api?.put("/telegram/groups/\(g.chatId)/record", Body(record: on)) ?? groups }
        catch { fail("Couldn’t turn \(on ? "on" : "off") summaries for “\(g.title ?? "the group")”.", error) }
    }

    private func groupAction(_ g: TelegramGroup, allow: Bool) async {
        guard let api else { return }
        do {
            if allow {
                groups = try await api.post("/telegram/groups/\(g.chatId)/allow", [String: String]())
            } else {
                try await api.delete("/telegram/groups/\(g.chatId)")
                groups = (try? await api.get("/telegram/groups")) ?? []
            }
        } catch { fail("Couldn’t \(allow ? "allow" : "leave") “\(g.title ?? "the group")”.", error) }
    }

    private func fail(_ what: String, _ error: Error) {
        self.error = "\(what) Try again in a moment. (\(error.localizedDescription))"
    }

    private func setOwner(_ id: Int64?) async {
        guard let api, let id else { return }
        do {
            let _: TelegramOwner = try await api.put("/telegram/owner", TelegramOwner(telegramUserId: id))
            ownerField = ""
            await load()
        } catch { fail("Couldn’t set the owner.", error) }
    }
}
