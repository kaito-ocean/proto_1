import AppKit
import SwiftUI

/// Settings, by category: a sidebar of pages, each a short grouped form. Every control keeps its own backend
/// call and saves on its own (only the AI connection has an explicit Save, so a typo can't break chat).
struct SettingsView: View {
    enum Page: String, CaseIterable, Identifiable {
        case general = "General", ai = "AI Assistant", agent = "Agent", assistant = "Daily Assistant & Check-ins", notifications = "Notifications", weather = "Weather",
             calendar = "Calendar & Scheduling", academics = "Academics & Canvas", notion = "Notion", telegram = "Telegram",
             programs = "Programs", data = "Data & Storage", privacy = "Privacy & Security", about = "About"
        var id: String { rawValue }
        var icon: String {
            switch self {
            case .general: "gearshape"
            case .ai: "sparkles"
            case .agent: "cpu"
            case .assistant: "sun.max"
            case .notifications: "bell"
            case .weather: "cloud.sun"
            case .calendar: "calendar"
            case .academics: "graduationcap"
            case .notion: "doc.text"
            case .telegram: "paperplane"
            case .programs: "app.badge.checkmark"
            case .data: "externaldrive"
            case .privacy: "lock.shield"
            case .about: "info.circle"
            }
        }
        static let groups: [(String, [Page])] = [
            ("App", [.general, .ai, .agent, .assistant, .notifications, .weather]),
            ("Integrations", [.calendar, .academics, .notion, .telegram]),
            ("System", [.programs, .data, .privacy, .about]),
        ]
    }

    @AppStorage("settingsPage") private var page: Page = .general

    @FocusState private var listFocused: Bool

    var body: some View {
        HSplitView {
            ScrollView {  // the app's own rows, so the selection follows the theme
                VStack(alignment: .leading, spacing: Space.xxs) {
                    ForEach(Page.groups, id: \.0) { title, pages in
                        Text(title)
                            .font(.overline).foregroundStyle(Theme.textMuted)
                            .padding(.horizontal, Space.sm)
                            .padding(.top, title == Page.groups.first?.0 ? Space.xs : Space.md)
                            .padding(.bottom, Space.xxs)
                            .accessibilityAddTraits(.isHeader)
                        ForEach(pages) { p in
                            SidebarRow(title: p.rawValue, icon: p.icon, selected: page == p,
                                       focused: listFocused && page == p) { page = p }
                        }
                    }
                }
                .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
                .focusable()  // Tab to the list, then ↑/↓ moves between pages
                .focused($listFocused)
                .focusEffectDisabled()  // the selected row shows the ring instead
                .onMoveCommand { direction in
                    let all = Page.groups.flatMap(\.1)
                    guard let i = all.firstIndex(of: page) else { return }
                    if direction == .up, i > 0 { page = all[i - 1] }
                    if direction == .down, i < all.count - 1 { page = all[i + 1] }
                }
            }
            .frame(minWidth: 200, idealWidth: 220, maxWidth: 260)

            Form {
                switch page {
                case .general: GeneralSettingsPage()
                case .ai:
                    AISettingsSection()
                    MemorySettingsSection()
                case .agent: AgentSettingsSection()
                case .assistant: AssistantSettingsSection()
                case .notifications: NotificationSettingsSection()
                case .weather: WeatherSettingsSection()
                case .calendar:
                    GoogleSettingsSection()
                    SchedulingSettingsSection()
                case .academics:
                    CanvasSettingsSection()
                    AcademicSettingsSection()
                case .notion: NotionSettingsSection()
                case .telegram: TelegramSettingsSection()
                case .programs: ProgramsSettingsSection()
                case .data: DataSettingsSection()
                case .privacy: PrivacySettingsSection()
                case .about: AboutSettingsSection()
                }
            }
            .formStyle(.grouped)
            .themedScroll()
            .id(page)  // each page loads fresh
            .frame(minWidth: 520, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Settings")
    }
}

/// A small "Saved" / error line shown next to the controls that changed. VoiceOver reads both out.
struct SaveStatus: View {
    let message: String?
    let error: String?
    var onDismiss: (() -> Void)? = nil
    var onRetry: (() -> Void)? = nil
    var body: some View {
        if let error { ErrorBanner(message: error, onDismiss: onDismiss, onRetry: onRetry) }
        else if let message {
            Label(message, systemImage: "checkmark.circle.fill").font(.captionText).foregroundStyle(Theme.success)
                .onAppear { AccessibilityNotification.Announcement(message).post() }
        }
    }
}

// MARK: - General

private struct GeneralSettingsPage: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @AppStorage("appearance") private var appearance = Appearance.dark.rawValue
    @AppStorage(AppStyle.key) private var style = AppStyle.standard.rawValue
    @State private var general: GeneralSettings?
    @State private var savedGeneral: GeneralSettings?
    @State private var message: String?
    @State private var error: String?

    var body: some View {
        Section {
            if let binding = Binding($general) {
                TextField("Your name", text: Binding(get: { binding.wrappedValue.userName ?? "" },
                                                     set: { binding.wrappedValue.userName = $0 }),
                          prompt: Text("What should the assistant call you?"))
                Toggle("Set time zone automatically", isOn: Binding(
                    get: { binding.wrappedValue.autoTimezone ?? true },
                    set: { on in
                        binding.wrappedValue.autoTimezone = on
                        if on { binding.wrappedValue.timezone = TimeZone.current.identifier }
                    }))
                Picker("Time zone", selection: binding.timezone) {
                    ForEach(TimeZone.knownTimeZoneIdentifiers.sorted(), id: \.self) { Text($0).tag($0) }
                }
                .disabled(binding.wrappedValue.autoTimezone ?? true)
                Picker("Date format", selection: binding.dateFormat) {
                    ForEach(AppTime.Order.allCases, id: \.self) { Text(AppTime.example($0)).tag($0.rawValue) }
                }
                Picker("Week starts on", selection: binding.weekStart) {
                    Text("Monday").tag("monday")
                    Text("Sunday").tag("sunday")
                }
                SaveStatus(message: message, error: error, onDismiss: { error = nil })
            } else if let error {
                ErrorBanner(message: error, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading your settings…")
            }
        } header: {
            Text("General")
        } footer: {
            Text("The assistant calls you by your name. Time zone, date format and week start apply to every screen. With the time zone set automatically, proto_1 follows your Mac's time zone, so when you travel your calendar, reminders and briefings switch to local time on their own. Changes save automatically.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await load() }
        .onChange(of: events.timeVersion) {  // the Mac's time zone changed while this page is open
            guard general == savedGeneral else { return }
            Task {
                if let s: AllSettings = try? await api?.get("/settings") { general = s.general; savedGeneral = s.general }
            }
        }
        .task(id: general) {
            guard let g = general, let saved = savedGeneral, g != saved else { return }
            try? await Task.sleep(for: .milliseconds(600))
            if Task.isCancelled { return }
            await save(g)
        }
        Section {
            Picker("Theme", selection: $style) {
                ForEach(AppStyle.allCases) { Text($0.label).tag($0.rawValue) }
            }
            .pickerStyle(.segmented)
            Picker("Mode", selection: $appearance) {
                ForEach(Appearance.allCases) { Text($0.label).tag($0.rawValue) }
            }
            .pickerStyle(.segmented)
            .disabled(style != AppStyle.standard.rawValue)
        } header: {
            Text("Appearance")
        } footer: {
            Text(style == AppStyle.terminal.rawValue
                 ? "Terminal: amber on black, monospaced text, dashed outlines and faint scanlines. It's always dark."
                 : style == AppStyle.terminalBlue.rawValue
                 ? "Terminal Blue: the Terminal look — monospaced text, dashed outlines, scanlines — in Orbit's deep-space blues. It's always dark."
                 : style == AppStyle.orbit.rawValue
                 ? "Orbit: deep-space navy with glowing blue, rounded cards and a faint starfield. It's always dark."
                 : "Default is the standard proto_1 look, in dark, light or following your Mac.")
                .font(.captionText).foregroundStyle(.secondary)
        }
    }

    private func load() async {
        error = nil
        do {
            let s: AllSettings = try await api!.get("/settings")
            general = s.general
            savedGeneral = s.general
        } catch { self.error = "Couldn’t load your settings. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func save(_ g: GeneralSettings) async {
        do {
            var body = g
            body.userName = g.userName ?? ""  // always send it, so clearing the field clears the name
            let saved: GeneralSettings = try await api!.patch("/settings/general", body)
            savedGeneral = saved
            if general == g { general = saved }
            events.applyTime(saved)
            error = nil
            message = "Saved"
            try? await Task.sleep(for: .seconds(2))
            if message == "Saved" { message = nil }
        } catch {
            self.error = "Couldn’t save your general settings. Change one again to retry. (\(error.localizedDescription))"
        }
    }
}

// MARK: - AI

private struct AISettingsSection: View {
    @Environment(\.api) private var api
    @State private var ai: AISettings?
    @State private var savedAI: AISettings?
    @State private var status: AIStatus?
    @State private var testing = false
    @State private var message: String?
    @State private var error: String?

    var body: some View {
        Section {
            if let binding = Binding($ai) {
                TextField("Ollama server URL", text: binding.ollamaUrl)
                ModelSwitcher(showsLabel: true) { name in
                    // Saved immediately (no Save needed); keep this form in step.
                    ai?.model = name
                    savedAI?.model = name
                    Task { await test() }
                }
                LabeledContent("Temperature") {
                    HStack {
                        Slider(value: binding.temperature, in: 0...2, step: 0.1).accessibilityLabel("Temperature")
                        Text(String(format: "%.1f", binding.wrappedValue.temperature)).monospacedDigit().frame(width: 32)
                    }
                }
                Stepper("Max response length: \(binding.wrappedValue.maxTokens) tokens",
                        value: binding.maxTokens, in: 64...16384, step: 256)
                Picker("Context window", selection: binding.contextLength) {
                    if ![4096, 8192, 16384, 32768].contains(binding.wrappedValue.contextLength) {
                        Text("\(binding.wrappedValue.contextLength) tokens").tag(binding.wrappedValue.contextLength)
                    }
                    ForEach([4096, 8192, 16384, 32768], id: \.self) { Text("\($0 / 1024)K tokens").tag($0) }
                }
                Toggle("Thinking mode (slower, better for hard problems)", isOn: binding.think)
                Toggle("Idle mode: quit the local AI when it isn't being used", isOn: binding.idleStop)
                    .help("Frees all of Ollama's memory. It starts again by itself for a chat, a Telegram message, "
                          + "a scheduled Agent task or insights; the first reply then takes a few seconds longer.")
                if binding.wrappedValue.idleStop {
                    Stepper("Quit after \(binding.wrappedValue.idleMinutes) minutes without use",
                            value: binding.idleMinutes, in: 1...240, step: binding.wrappedValue.idleMinutes < 10 ? 1 : 5)
                }
                HStack {
                    connectionStatus
                    Spacer()
                    Button(testing ? "Testing…" : "Test Connection") { Task { await test() } }.disabled(testing)
                    Button("Save") { Task { await save() } }
                        .keyboardShortcut("s").disabled(ai == savedAI)
                }
                SaveStatus(message: message, error: error, onDismiss: { error = nil })
            } else if let error {
                ErrorBanner(message: error, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading AI settings…")
            }
        } header: {
            Text("AI model (Ollama)")
        } footer: {
            Text("The assistant runs in Ollama on this Mac. 16K context is recommended (tools and notes need room); larger windows use more memory.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await load() }
    }

    @ViewBuilder private var connectionStatus: some View {
        if let s = status {
            HStack(spacing: Space.sm) {
                StatusDot(ok: s.reachable && s.modelAvailable)
                Text(s.reachable ? (s.modelAvailable ? "Connected · Ollama \(s.version ?? "")"
                                                     : (s.error ?? "Connected, but the chosen model isn’t in Ollama"))
                                 : (s.error ?? "Ollama isn’t reachable"))
                    .font(.captionText).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func load() async {
        guard let api else { return }
        error = nil
        do {
            let s: AllSettings = try await api.get("/settings")
            ai = s.ai
            savedAI = s.ai
        } catch { self.error = "Couldn’t load the AI settings. Try again in a moment. (\(error.localizedDescription))" }
        await test()
    }

    private func test() async {
        guard let api else { return }
        testing = true
        defer { testing = false }
        status = try? await api.get("/ai/status")
    }

    private func save() async {
        guard let api, let ai else { return }
        do {
            let saved: AISettings = try await api.patch("/settings/ai", ai)
            self.ai = saved
            savedAI = saved
            error = nil
            message = "AI settings saved"
            await test()
        } catch {
            self.error = "Couldn’t save the AI settings. Check the server URL, then click Save again. (\(error.localizedDescription))"
        }
    }
}

// MARK: - About

private struct AboutSettingsSection: View {
    @Environment(\.api) private var api
    @Environment(BackendManager.self) private var backend
    @State private var backendVersion: String?
    @State private var model: String?

    var body: some View {
        Section("About proto_1") {
            LabeledContent("App version", value: appVersion)
            LabeledContent("Backend version", value: backendVersion ?? "…")
            LabeledContent("AI model", value: model.map { $0 == "Unknown" ? $0 : "\($0) via Ollama" } ?? "…")
            LabeledContent("Mode", value: backend.launch.isDevelopment ? "Development (from source, hot reload)" : "Installed app")
            LabeledContent("macOS", value: ProcessInfo.processInfo.operatingSystemVersionString)
            LabeledContent("Logs") {
                Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([backend.logFile]) }
                    .buttonStyle(.link)
            }
            Text("Everything runs on this Mac: your data stays in the data folder, and the AI runs in Ollama.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task {
            struct Health: Decodable { let version: String }
            if let url = api?.baseURL.appending(path: "health"), let (data, _) = try? await URLSession.shared.data(from: url) {
                backendVersion = (try? JSONDecoder().decode(Health.self, from: data))?.version
            }
            if backendVersion == nil { backendVersion = "Not reachable" }
            model = ((try? await api?.get("/settings")) as AllSettings?)?.ai.model ?? "Unknown"
        }
    }

    private var appVersion: String {
        (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "development build"
    }
}
