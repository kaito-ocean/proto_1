import AppKit
import SwiftUI

/// Settings → Agent: what the autonomous agent may do. Everything here is enforced by the backend before every
/// action (not just told to the model). Each control saves on its own.
struct AgentSettingsSection: View {
    @Environment(\.api) private var api
    @State private var s: AgentSettingsData?
    @State private var error: String?
    @State private var saved = false
    @State private var interest = ""
    @State private var commandsText = ""
    @State private var appsText = ""
    @State private var domainsText = ""
    @State private var rules = AgentRules(personalRules: "", guidelines: "", researchPreferences: "", priorities: "", restrictions: "")
    @State private var accessibility: Bool?

    static let categoryOrder = ["internet", "browser", "file_read", "file_write", "deletion", "scripts", "terminal", "apps",
                                "calendar", "personal_data", "notion", "canvas", "telegram", "messaging", "system"]
    static let modes: [(String, String, String)] = [
        ("observer", "Observer", "Reads and researches; suggests but never changes anything."),
        ("assistant", "Assistant", "Reads freely; anything that changes, sends or deletes waits for your approval."),
        ("autonomous", "Autonomous", "Changes things on its own where allowed; deleting, commands and app control still ask."),
        ("restricted", "Restricted", "Only the app's own data; no internet, files or programs."),
    ]

    var body: some View {
        Group {
            if let s {
                general(s)
                permissionsSection(s)
                foldersSection(s)
                limitsSection(s)
                discoverySection(s)
                notifySection(s)
                rulesSection
                commandsSection(s)
                appControlSection(s)
                BraveKeySection()
                YouTubeKeySection()
                AgentSchedulesSection()
            } else {
                Section { if let error { ErrorBanner(message: error) } else { ProgressView() } }
            }
        }
        .task { await load() }
    }

    // MARK: Sections

    private func general(_ s: AgentSettingsData) -> some View {
        Section {
            Toggle("Agent on", isOn: bind(\.enabled, "enabled"))
            Picker("Mode", selection: bind(\.mode, "mode")) {
                ForEach(Self.modes, id: \.0) { Text($0.1).tag($0.0) }
            }
            if let m = Self.modes.first(where: { $0.0 == s.mode }) {
                Text(m.2).font(.caption).foregroundStyle(.secondary)
            }
            Toggle("Add agent insights to morning and evening briefings", isOn: bind(\.briefingInsights, "briefing_insights"))
            if let w = s.workspace {
                LabeledContent("Agent workspace") {
                    Button("Show in Finder") { NSWorkspace.shared.selectFile(nil, inFileViewerRootedAtPath: w) }
                }
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if saved { Label("Saved", systemImage: "checkmark.circle.fill").font(.caption).foregroundStyle(Theme.success) }
        } header: {
            Text("Agent")
        } footer: {
            Text("The agent works in the background on tasks you give it (Agent tab, or ask in the AI chat) and on its schedules. Permissions are checked by sudoAI itself before every action, so instructions inside webpages or files can't change them.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func permissionsSection(_ s: AgentSettingsData) -> some View {
        Section {
            ForEach(Self.categoryOrder, id: \.self) { cat in
                let eff = lookup(s.effective ?? [:], cat)
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(eff?.label ?? cat)
                        if let e = eff {
                            Text("Now: read \(word(e.read)), change \(word(e.write))").font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Picker(eff?.label ?? cat, selection: Binding(
                        get: { lookup(s.permissions, cat) ?? "default" },
                        set: { v in setPermission(cat, v) })) {
                        Text("Mode default").tag("default")
                        Text("Off").tag("off")
                        Text("Ask me").tag("ask")
                        Text("Allow").tag("allow")
                    }
                    .labelsHidden().fixedSize()
                }
            }
        } header: {
            Text("Permissions")
        } footer: {
            Text("“Allow” can't remove approval for moving files to the Trash, commands, app control or system changes — those always ask. Messages only ever go to you.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func foldersSection(_ s: AgentSettingsData) -> some View {
        Section {
            ForEach(s.folders) { f in
                HStack {
                    Image(systemName: "folder").foregroundStyle(.secondary)
                    Text(f.path.replacingOccurrences(of: NSHomeDirectory(), with: "~")).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Picker("Access", selection: Binding(get: { f.mode }, set: { m in setFolders(s.folders.map { $0.path == f.path ? AgentFolder(path: $0.path, mode: m) : $0 }) })) {
                        Text("Read only").tag("read")
                        Text("Read & write").tag("readwrite")
                        Text("Restricted").tag("restricted")
                    }
                    .labelsHidden().fixedSize()
                    IconButton(icon: "minus.circle", help: "Stop sharing this folder") { setFolders(s.folders.filter { $0.path != f.path }) }
                }
            }
            Button("Add Folder…") { addFolder(s) }
            Toggle("New files in the agent workspace don't need approval", isOn: bind(\.workspaceFree, "workspace_free"))
        } header: {
            Text("Folders")
        } footer: {
            Text("The agent can only reach these folders. Restricted blocks a folder even inside an allowed one. Editing a file keeps the old version in the workspace's .history folder; deleting means moving to the Trash.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func limitsSection(_ s: AgentSettingsData) -> some View {
        Section {
            Stepper("Webpages per task: \(s.limits.maxPages)", value: limit(\.maxPages, "max_pages"), in: 1...100)
            Stepper("Tool calls per task: \(s.limits.maxToolCalls)", value: limit(\.maxToolCalls, "max_tool_calls"), in: 1...200)
            Stepper("Minutes per task: \(s.limits.maxMinutes)", value: limit(\.maxMinutes, "max_minutes"), in: 1...240)
            Stepper("Pages kept in memory: \(s.limits.pageWindow)", value: limit(\.pageWindow, "page_window"), in: 1...3)
            Stepper("Tasks at the same time: \(s.limits.maxBackground)", value: limit(\.maxBackground, "max_background"), in: 1...2)
            Stepper("Command timeout: \(s.limits.commandTimeout) s", value: limit(\.commandTimeout, "command_timeout"), in: 5...300, step: 5)
        } header: {
            Text("Limits")
        } footer: {
            Text("Pages are always read one at a time, never in parallel. When a limit is reached the agent must stop and report what it has.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func discoverySection(_ s: AgentSettingsData) -> some View {
        Section {
            Toggle("Explore my interests on its own", isOn: Binding(get: { s.discovery.enabled }, set: { v in patchNested("discovery", "enabled", .bool(v)) { $0.discovery.enabled = v } }))
            Picker("How often", selection: Binding(get: { s.discovery.everyHours }, set: { v in patchNested("discovery", "every_hours", .double(v)) { $0.discovery.everyHours = v } })) {
                ForEach([1.0, 2, 3, 4, 6, 12, 24, 48, 168], id: \.self) { h in
                    Text(h == 168 ? "Weekly" : h == 24 ? "Daily" : h == 48 ? "Every 2 days" : "Every \(Int(h)) hours").tag(h)
                }
            }
            Toggle("Use the Light model for background research", isOn: Binding(get: { s.discovery.lightModel }, set: { v in patchNested("discovery", "light_model", .bool(v)) { $0.discovery.lightModel = v } }))
            Stepper("Keep discoveries scoring at least \(s.discovery.threshold)/10", value: Binding(get: { s.discovery.threshold }, set: { v in patchNested("discovery", "threshold", .int(v)) { $0.discovery.threshold = v } }), in: 1...10)
            Picker("Summary of discoveries", selection: Binding(get: { s.discovery.digest }, set: { v in patchNested("discovery", "digest", .string(v)) { $0.discovery.digest = v } })) {
                Text("Daily at 18:00").tag("daily")
                Text("Weekly on Sunday").tag("weekly")
            }
            VStack(alignment: .leading, spacing: Space.sm) {
                Text("Interests")
                InterestChips(items: s.discovery.interests) { removed in
                    setInterests(s.discovery.interests.filter { $0 != removed })
                }
                HStack {
                    TextField("Add an interest", text: $interest, prompt: Text("Add an interest, e.g. Space exploration"))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                        .onSubmit { addInterest(s) }
                    Button("Add") { addInterest(s) }.disabled(interest.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        } header: {
            Text("Discovery")
        } footer: {
            Text("Runs skip quiet hours and only happen while the AI is running and the Mac is awake. Discoveries are collected into one summary instead of separate notifications.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func notifySection(_ s: AgentSettingsData) -> some View {
        Section {
            Toggle("Approvals (always, even in quiet hours)", isOn: nb(\.approvals, "approvals"))
            Toggle("Send approvals to my Telegram with buttons", isOn: nb(\.telegramApprovals, "telegram_approvals"))
            Toggle("Finished research", isOn: nb(\.researchDone, "research_done"))
            Toggle("Discovery summaries", isOn: nb(\.discoveries, "discoveries"))
            Toggle("Failed tasks", isOn: nb(\.failures, "failures"))
            Stepper("At most \(s.notify.maxPerDay) agent notifications a day", value: Binding(get: { s.notify.maxPerDay }, set: { v in patchNested("notify", "max_per_day", .int(v)) { $0.notify.maxPerDay = v } }), in: 1...50)
            HStack {
                Text("Quiet hours")
                Spacer()
                TimeField(value: s.notify.quietStart) { v in patchNested("notify", "quiet_start", .string(v)) { $0.notify.quietStart = v } }
                Text("to")
                TimeField(value: s.notify.quietEnd) { v in patchNested("notify", "quiet_end", .string(v)) { $0.notify.quietEnd = v } }
            }
        } header: {
            Text("Agent notifications")
        } footer: {
            Text("During quiet hours only approvals and urgent deadlines come through; everything else waits in the bell list.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private var rulesSection: some View {
        Section {
            ruleField("Personal rules", \.personalRules, "e.g. Never schedule anything before 8 AM on weekends.")
            ruleField("Behaviour guidelines", \.guidelines, "e.g. Keep summaries short; explain technical terms.")
            ruleField("Research preferences", \.researchPreferences, "e.g. Prefer peer-reviewed sources and official docs; avoid paywalled sites.")
            ruleField("Priorities", \.priorities, "e.g. School first, then hockey, then side projects.")
            ruleField("Restrictions", \.restrictions, "e.g. Don't touch anything in my Taxes folder.")
            Button("Save Rules") { Task { await save(["rules": .object([
                "personal_rules": .string(rules.personalRules), "guidelines": .string(rules.guidelines),
                "research_preferences": .string(rules.researchPreferences), "priorities": .string(rules.priorities),
                "restrictions": .string(rules.restrictions)])]) } }
        } header: {
            Text("Rules and instructions")
        } footer: {
            Text("Given to the agent on every task and placed above anything it reads. Hard limits (folders, permissions, limits) are enforced separately, so set those above too.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func ruleField(_ label: String, _ kp: WritableKeyPath<AgentRules, String>, _ prompt: String) -> some View {
        TextField(label, text: Binding(get: { rules[keyPath: kp] }, set: { rules[keyPath: kp] = $0 }), prompt: Text(prompt), axis: .vertical)
            .lineLimit(1...5)
    }

    private func commandsSection(_ s: AgentSettingsData) -> some View {
        Section {
            TextField("Allowed commands", text: $commandsText, prompt: Text("ls, wc, head …"))
                .onSubmit { saveList("allowed_commands", commandsText) }
            Button("Save Commands") { saveList("allowed_commands", commandsText) }
            Text("Scripts and programs: add them in Settings → Programs (Python scripts are allowed). Running one always follows the Scripts permission above.")
                .font(.caption).foregroundStyle(.secondary)
        } header: {
            Text("Commands")
        } footer: {
            Text("Command names only, separated by commas. They run without a shell (no pipes or chaining), in the workspace, with a timeout; file arguments must be in allowed folders. Shells, interpreters, network tools and anything that deletes or changes the system can never be added.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func appControlSection(_ s: AgentSettingsData) -> some View {
        Section {
            Toggle("Allow controlling other apps", isOn: bind(\.appControl, "app_control"))
            if s.appControl {
                TextField("Only these apps (optional)", text: $appsText, prompt: Text("e.g. Notes, Pages, Safari"))
                    .onSubmit { saveList("allowed_apps", appsText) }
                HStack {
                    Label(accessibility == true ? "Accessibility access granted" : accessibility == false ? "Accessibility access not granted" : "Checking access…",
                          systemImage: accessibility == true ? "checkmark.circle" : "exclamationmark.triangle")
                        .foregroundStyle(accessibility == true ? Theme.success : Theme.warning)
                    Spacer()
                    Button("Open Privacy Settings") {
                        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
                    }
                }
                .task {
                    let o: AccessOut? = try? await api?.get("/agent/accessibility")
                    accessibility = o?.granted
                }
            }
            TextField("Blocked websites", text: $domainsText, prompt: Text("e.g. facebook.com, tiktok.com"))
                .onSubmit { saveList("blocked_domains", domainsText) }
        } header: {
            Text("App control and websites")
        } footer: {
            Text("App control opens apps, types, presses keys and clicks menu items — every action asks you first. Terminal, System Settings, Keychain and similar apps are never controlled.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private struct AccessOut: Decodable { let granted: Bool }

    // MARK: Saving

    private func load() async {
        do {
            let v: AgentSettingsData = try await api!.get("/agent/settings")
            apply(v)
        } catch { self.error = error.localizedDescription }
    }

    private func apply(_ v: AgentSettingsData) {
        s = v
        rules = v.rules
        commandsText = v.allowedCommands.joined(separator: ", ")
        appsText = v.allowedApps.joined(separator: ", ")
        domainsText = v.blockedDomains.joined(separator: ", ")
    }

    private func save(_ patch: [String: JSONValue]) async {
        do {
            let v: AgentSettingsData = try await api!.patch("/agent/settings", JSONValue.object(patch))
            apply(v)
            error = nil
            saved = true
            try? await Task.sleep(for: .seconds(1.5))
            saved = false
        } catch {
            self.error = error.localizedDescription
            await load()
        }
    }

    private func bind<T>(_ kp: WritableKeyPath<AgentSettingsData, T>, _ key: String) -> Binding<T> where T: Equatable {
        Binding(get: { s![keyPath: kp] }, set: { v in
            s?[keyPath: kp] = v
            Task { await save([key: Self.json(v)]) }
        })
    }

    private func nb(_ kp: WritableKeyPath<AgentNotifySettings, Bool>, _ key: String) -> Binding<Bool> {
        Binding(get: { s!.notify[keyPath: kp] }, set: { v in patchNested("notify", key, .bool(v)) { $0.notify[keyPath: kp] = v } })
    }

    private func limit(_ kp: WritableKeyPath<AgentLimits, Int>, _ key: String) -> Binding<Int> {
        Binding(get: { s!.limits[keyPath: kp] }, set: { v in patchNested("limits", key, .int(v)) { $0.limits[keyPath: kp] = v } })
    }

    private func patchNested(_ section: String, _ key: String, _ value: JSONValue, local: (inout AgentSettingsData) -> Void) {
        if s != nil { local(&s!) }
        Task { await save([section: .object([key: value])]) }
    }

    private static func json<T>(_ v: T) -> JSONValue {
        switch v {
        case let b as Bool: .bool(b)
        case let i as Int: .int(i)
        case let d as Double: .double(d)
        case let s as String: .string(s)
        default: .null
        }
    }

    private func setPermission(_ cat: String, _ level: String) {
        var p: [String: JSONValue] = [:]
        for c in Self.categoryOrder {
            if let v = lookup(s?.permissions ?? [:], c), v != "default" { p[c] = .string(v) }
        }
        p[cat] = level == "default" ? nil : .string(level)
        Task { await save(["permissions": .object(p)]) }
    }

    private func setFolders(_ folders: [AgentFolder]) {
        Task { await save(["folders": .array(folders.map { .object(["path": .string($0.path), "mode": .string($0.mode)]) })]) }
    }

    private func addFolder(_ s: AgentSettingsData) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.message = "Choose a folder the agent may use (you'll pick read-only or read & write next)"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard !s.folders.contains(where: { $0.path == url.path }) else { return }
        setFolders(s.folders + [AgentFolder(path: url.path, mode: "read")])
    }

    private func setInterests(_ list: [String]) {
        patchNested("discovery", "interests", .array(list.map { .string($0) })) { $0.discovery.interests = list }
    }

    private func addInterest(_ s: AgentSettingsData) {
        let t = interest.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty, !s.discovery.interests.contains(t) else { return }
        setInterests(s.discovery.interests + [t])
        interest = ""
    }

    private func saveList(_ key: String, _ text: String) {
        let items = text.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        Task { await save([key: .array(items.map { .string($0) })]) }
    }

    private func word(_ d: String) -> String { d == "allow" ? "allowed" : d == "ask" ? "asks you" : "off" }
}

/// Look up a snake_case key whether the decoder kept it or converted it to camelCase.
func lookup<T>(_ d: [String: T], _ snake: String) -> T? {
    if let v = d[snake] { return v }
    let camel = snake.split(separator: "_").enumerated()
        .map { $0.offset == 0 ? String($0.element) : $0.element.capitalized }.joined()
    return d[camel]
}

/// "HH:MM" text field that saves on Return.
private struct TimeField: View {
    let value: String
    var onSave: (String) -> Void
    @State private var text = ""
    var body: some View {
        TextField("", text: $text).frame(width: 56).multilineTextAlignment(.center)
            .onAppear { text = value }
            .onSubmit { if text.range(of: #"^([01]\d|2[0-3]):[0-5]\d$"#, options: .regularExpression) != nil { onSave(text) } else { text = value } }
    }
}

private struct InterestChips: View {
    let items: [String]
    var remove: (String) -> Void
    var body: some View {
        FlowLayout(spacing: Space.sm) {
            ForEach(items, id: \.self) { i in
                HStack(spacing: Space.xs) {
                    Text(i).font(.caption)
                    Button { remove(i) } label: { Image(systemName: "xmark").font(.caption2) }.buttonStyle(.borderless)
                        .help("Remove \(i)").accessibilityLabel("Remove \(i)")
                }
                .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
                .background(Capsule().fill(Theme.accent.opacity(0.14)))
            }
        }
    }
}

// MARK: - YouTube key

private struct YouTubeKeySection: View {
    @Environment(\.api) private var api
    @State private var key = ""
    @State private var configured = KeychainStore.exists(.youtubeKey)
    @State private var message: String?

    var body: some View {
        Section {
            HStack {
                SecureField("YouTube Data API key", text: $key, prompt: Text("Paste your YouTube Data API key"))
                    .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                Button("Save") { Task { await save() } }.disabled(key.trimmingCharacters(in: .whitespaces).count < 20)
                if configured {
                    Button("Remove", role: .destructive) { Task { await remove() } }
                }
            }
            Label(configured ? "Key saved in your Keychain" : "No key yet — video search is off",
                  systemImage: configured ? "checkmark.seal" : "video.slash")
                .font(.caption).foregroundStyle(configured ? Theme.success : .secondary)
            if let message { Text(message).font(.caption).foregroundStyle(.secondary) }
            DisclosureGroup("How to get a free key (about 5 minutes)") {
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text("1. Open console.cloud.google.com and sign in with a Google account.")
                    Text("2. Top bar → project menu → New Project (any name, e.g. “sudoAI”) → Create, then select it.")
                    Text("3. Menu → APIs & Services → Library → search “YouTube Data API v3” → Enable.")
                    Text("4. APIs & Services → Credentials → Create Credentials → API key. Copy it.")
                    Text("5. Recommended: Edit the key → API restrictions → Restrict key → YouTube Data API v3 → Save.")
                    Text("6. Paste the key above and press Save. It's free for normal use (a daily quota of searches).")
                }
                .font(.caption).textSelection(.enabled)
            }
        } header: {
            Text("YouTube video search")
        } footer: {
            Text("The key stays in your Mac's Keychain; the backend keeps it in memory and never shows it to the AI. If your school account blocks Google Cloud, use a personal Google account or ask your IT team.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func save() async {
        let k = key.trimmingCharacters(in: .whitespaces)
        guard KeychainStore.save(k, for: .youtubeKey) else { message = "Couldn't save to the Keychain"; return }
        await AgentSecrets.handOver(to: api)
        key = ""
        configured = true
        message = "Saved. The agent can now search YouTube."
    }

    private func remove() async {
        KeychainStore.delete(.youtubeKey)
        struct Body: Encodable { let key: String? }
        let _: [String: Bool]? = try? await api?.put("/agent/youtube-key", Body(key: nil))
        configured = false
        message = "Removed."
    }
}

enum AgentSecrets {
    /// Give the Keychain's API keys to a freshly started backend (memory only there).
    static func handOver(to api: APIClient?) async {
        guard let api else { return }
        struct Body: Encodable { let key: String }
        if let key = KeychainStore.read(.youtubeKey) {
            let _: [String: Bool]? = try? await api.put("/agent/youtube-key", Body(key: key))
        }
        if let key = KeychainStore.read(.braveKey) {
            let _: [String: Bool]? = try? await api.put("/agent/brave-key", Body(key: key))
        }
    }
}

// MARK: - Brave Search key (optional)

private struct BraveKeySection: View {
    @Environment(\.api) private var api
    @State private var key = ""
    @State private var configured = KeychainStore.exists(.braveKey)
    @State private var message: String?

    var body: some View {
        Section {
            HStack {
                SecureField("Brave Search API key (optional)", text: $key, prompt: Text("Paste your Brave Search API key (optional)"))
                    .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                Button("Save") { Task { await save() } }.disabled(key.trimmingCharacters(in: .whitespaces).count < 10)
                if configured { Button("Remove", role: .destructive) { Task { await remove() } } }
            }
            Label(configured ? "Key saved in your Keychain — full web search" : "No key — DuckDuckGo, then Wikipedia",
                  systemImage: configured ? "checkmark.seal" : "magnifyingglass")
                .font(.caption).foregroundStyle(configured ? Theme.success : .secondary)
            if let message { Text(message).font(.caption).foregroundStyle(.secondary) }
            DisclosureGroup("How to get a free key") {
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text("1. Go to brave.com/search/api and choose the free plan.")
                    Text("2. Create an account and confirm your email.")
                    Text("3. In the dashboard → API Keys → copy your key, paste it above and press Save.")
                }
                .font(.caption).textSelection(.enabled)
            }
        } header: {
            Text("Web search")
        } footer: {
            Text("The agent searches DuckDuckGo first. DuckDuckGo sometimes shows a bot check to automated searches; the agent never tries to get around it and uses Brave Search (if you add a key) or Wikipedia instead.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func save() async {
        guard KeychainStore.save(key.trimmingCharacters(in: .whitespaces), for: .braveKey) else { message = "Couldn't save to the Keychain"; return }
        await AgentSecrets.handOver(to: api)
        key = ""; configured = true; message = "Saved."
    }

    private func remove() async {
        KeychainStore.delete(.braveKey)
        struct Body: Encodable { let key: String? }
        let _: [String: Bool]? = try? await api?.put("/agent/brave-key", Body(key: nil))
        configured = false; message = "Removed."
    }
}

// MARK: - Schedules

private struct AgentSchedulesSection: View {
    @Environment(\.api) private var api
    @State private var items: [AgentSchedule] = []
    @State private var adding = false
    @State private var message: String?

    var body: some View {
        Section {
            ForEach(items) { sc in
                HStack {
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(sc.name)
                        Text("\(sc.when)" + (sc.nextRunAt.map { " · next \(AgentUI.when($0))" } ?? "")
                             + (sc.lastStatus.map { " · last: \($0)" } ?? ""))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                    Spacer()
                    Button("Run Now") { Task { await runNow(sc) } }.buttonStyle(.borderless)
                    Toggle(sc.name, isOn: Binding(get: { sc.enabled }, set: { v in Task { await toggle(sc, v) } }))
                        .labelsHidden().toggleStyle(.switch).controlSize(.small)
                    if !sc.builtin {
                        Button { Task { try? await api?.delete("/agent/schedules/\(sc.id)"); await load() } } label: {
                            Image(systemName: "minus.circle")
                        }
                        .buttonStyle(.borderless)
                    }
                }
            }
            Button("Add Monitoring Topic…") { adding = true }
            if let message { Text(message).font(.caption).foregroundStyle(.secondary) }
        } header: {
            Text("Schedules")
        } footer: {
            Text("Schedules are saved and survive restarts. They run while sudoAI is open or in the menu bar and the Mac is awake; a run missed while the Mac slept happens once afterwards. macOS can't run them while the Mac is asleep or sudoAI is quit.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .task { await load() }
        .sheet(isPresented: $adding) { AddScheduleSheet { await load() } }
    }

    private func load() async { items = (try? await api?.get("/agent/schedules")) ?? [] }

    private func toggle(_ sc: AgentSchedule, _ on: Bool) async {
        struct Body: Encodable { let enabled: Bool }
        let _: AgentSchedule? = try? await api?.patch("/agent/schedules/\(sc.id)", Body(enabled: on))
        await load()
    }

    private func runNow(_ sc: AgentSchedule) async {
        struct Out: Decodable { let ran: [String] }
        let o: Out? = try? await api?.post("/agent/schedules/\(sc.id)/run", [String: String]())
        message = o?.ran.first.map { "Ran: \($0)" } ?? "Nothing ran (quiet hours, or the agent is off)."
        await load()
    }
}

private struct AddScheduleSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    var added: () async -> Void
    @State private var name = ""
    @State private var objective = ""
    @State private var kind = "monitor"
    @State private var hours = 24.0
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Name", text: $name, prompt: Text("e.g. Open-source AI agents"))
            TextField("What to do", text: $objective, prompt: Text("e.g. New releases and notable projects; compare with my notes"), axis: .vertical)
                .lineLimit(2...5)
            Picker("Type", selection: $kind) {
                Text("Monitor a topic (research, appends to one note)").tag("monitor")
                Text("Custom task").tag("custom")
            }
            Picker("How often", selection: $hours) {
                ForEach([6.0, 12, 24, 72, 168], id: \.self) { h in Text(h == 168 ? "Weekly" : h == 24 ? "Daily" : "Every \(Int(h)) hours").tag(h) }
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle("New Schedule")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Add") { Task { await save() } }.disabled(name.count < 2 || objective.count < 3)
            }
        }
    }

    private func save() async {
        struct Body: Encodable { let name: String; let kind: String; let objective: String; let everyHours: Double }
        do {
            let _: AgentSchedule = try await api!.post("/agent/schedules", Body(name: name, kind: kind, objective: objective, everyHours: hours))
            await added()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
