import AppKit
import SwiftUI

struct SettingsView: View {
    @Environment(\.api) private var api
    @Environment(BackendManager.self) private var backend
    @AppStorage("appearance") private var appearance = Appearance.dark.rawValue

    @State private var ai: AISettings?
    @State private var savedAI: AISettings?
    @State private var general: GeneralSettings?
    @State private var savedGeneral: GeneralSettings?
    @Environment(DataEvents.self) private var events
    @State private var models: [OllamaModel] = []
    @State private var status: AIStatus?
    @State private var testing = false
    @State private var message: String?
    @State private var error: String?

    var body: some View {
        Form {
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if let message { Text(message).foregroundStyle(.green) }
            aiSection
            generalSection
            Section("Appearance") {
                Picker("Theme", selection: $appearance) {
                    ForEach(Appearance.allCases) { Text($0.label).tag($0.rawValue) }
                }
                .pickerStyle(.segmented)
            }
            NotificationSettingsSection()
            MemorySettingsSection()
            NotionSettingsSection()
            backendSection
        }
        .formStyle(.grouped)
        .navigationTitle("Settings")
        .task { await load() }
    }

    // MARK: AI

    @ViewBuilder private var aiSection: some View {
        Section("AI (Ollama)") {
            if let binding = Binding($ai) {
                TextField("Ollama server URL", text: binding.ollamaUrl)
                Picker("Model", selection: binding.model) {
                    if !models.contains(where: { $0.name == binding.wrappedValue.model }) {
                        Text("\(binding.wrappedValue.model) (not installed)").tag(binding.wrappedValue.model)
                    }
                    ForEach(models) { m in
                        Text([m.name, m.parameterSize].compactMap { $0 }.joined(separator: " · ")).tag(m.name)
                    }
                }
                LabeledContent("Temperature") {
                    HStack {
                        Slider(value: binding.temperature, in: 0...1.5, step: 0.1)
                        Text(String(format: "%.1f", binding.wrappedValue.temperature)).monospacedDigit().frame(width: 32)
                    }
                }
                Stepper("Max response length: \(binding.wrappedValue.maxTokens) tokens",
                        value: binding.maxTokens, in: 256...8192, step: 256)
                Picker("Context window", selection: binding.contextLength) {
                    ForEach([4096, 8192, 16384, 32768], id: \.self) { Text("\($0 / 1024)K tokens").tag($0) }
                }
                Toggle("Thinking mode (slower, better for hard problems)", isOn: binding.think)
                Text("The assistant's tools and your notes need room: 16K is recommended. Larger windows use more memory; on a 16 GB Mac, stay at 16K or below.")
                    .font(.caption).foregroundStyle(.secondary)
                HStack {
                    connectionStatus
                    Spacer()
                    Button(testing ? "Testing…" : "Test Connection") { Task { await test() } }.disabled(testing)
                    Button("Save") { Task { await saveAI() } }
                        .keyboardShortcut("s").disabled(ai == savedAI)
                }
            } else {
                ProgressView()
            }
        }
    }

    @ViewBuilder private var connectionStatus: some View {
        if let s = status {
            HStack(spacing: 6) {
                StatusDot(ok: s.reachable && s.modelAvailable)
                Text(s.reachable ? (s.modelAvailable ? "Connected · Ollama \(s.version ?? "")" : (s.error ?? "")) : (s.error ?? "Not reachable"))
                    .font(.caption).lineLimit(3)
            }
        }
    }

    // MARK: General

    @ViewBuilder private var generalSection: some View {
        Section("General") {
            if let binding = Binding($general) {
                TextField("Your name", text: Binding(get: { binding.wrappedValue.userName ?? "" },
                                                     set: { binding.wrappedValue.userName = $0 }),
                          prompt: Text("What should the assistant call you?"))
                Text("The assistant calls you by this name. Changes apply from your next message.")
                    .font(.caption).foregroundStyle(.secondary)
                Picker("Time zone", selection: binding.timezone) {
                    ForEach(TimeZone.knownTimeZoneIdentifiers.sorted(), id: \.self) { Text($0).tag($0) }
                }
                Picker("Date format", selection: binding.dateFormat) {
                    Text("MM/DD/YYYY").tag("MDY")
                    Text("DD/MM/YYYY").tag("DMY")
                    Text("YYYY-MM-DD").tag("YMD")
                }
                Picker("Week starts on", selection: binding.weekStart) {
                    Text("Monday").tag("monday")
                    Text("Sunday").tag("sunday")
                }
            }
        }
        .task(id: general) {
            // Save shortly after you stop typing (not on every keystroke).
            guard let g = general, let saved = savedGeneral, g != saved else { return }
            try? await Task.sleep(for: .milliseconds(600))
            if Task.isCancelled { return }
            await saveGeneral(g)
        }
    }

    // MARK: Backend

    private var backendSection: some View {
        Section("Backend") {
            LabeledContent("Mode", value: backend.launch.isDevelopment ? "Development (uv, hot reload)" : "Production (bundled)")
            LabeledContent("Address", value: api?.baseURL.absoluteString ?? "-")
            LabeledContent("Started by", value: backend.ownsProcess ? "This app" : "Another sudoAI window/instance")
            LabeledContent("Data folder") {
                Button(backend.launch.dataDir.path) { NSWorkspace.shared.open(backend.launch.dataDir) }
                    .buttonStyle(.link).lineLimit(1).truncationMode(.middle)
            }
        }
    }

    // MARK: Actions

    private func load() async {
        guard let api else { return }
        do {
            let s: AllSettings = try await api.get("/settings")
            ai = s.ai
            savedAI = s.ai
            general = s.general
            savedGeneral = s.general
        } catch { self.error = error.localizedDescription }
        await test()
    }

    private func test() async {
        guard let api else { return }
        testing = true
        defer { testing = false }
        status = try? await api.get("/ai/status")
        models = (try? await api.get("/ai/models")) ?? []
    }

    private func saveAI() async {
        guard let api, let ai else { return }
        do {
            let saved: AISettings = try await api.patch("/settings/ai", ai)
            self.ai = saved
            savedAI = saved
            flash("AI settings saved")
            await test()
        } catch { self.error = error.localizedDescription }
    }

    private func saveGeneral(_ g: GeneralSettings) async {
        do {
            var body = g
            body.userName = g.userName ?? ""  // always send it, so clearing the field clears the name
            let saved: GeneralSettings = try await api!.patch("/settings/general", body)
            savedGeneral = saved
            if general == g { general = saved }  // show the cleaned-up name (extra spaces removed)
            events.dataChanged()
            flash("Saved")
        } catch { self.error = error.localizedDescription }
    }

    private func flash(_ text: String) {
        message = text
        Task {
            try? await Task.sleep(for: .seconds(2))
            if message == text { message = nil }
        }
    }
}
