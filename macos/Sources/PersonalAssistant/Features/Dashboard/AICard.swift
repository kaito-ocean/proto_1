import SwiftUI

/// Dashboard box for the local AI: pick which model to launch (works while the AI is off), start or stop
/// Ollama, and see what is loaded in memory.
struct AIAssistantCard: View {
    @Environment(\.api) private var api

    @State private var status: AIStatus?
    @State private var models: [OllamaModel] = []
    @State private var selected: String?
    @State private var ollamaURL: String?
    @State private var phase: Phase = .idle
    @State private var error: String?
    @State private var help = false

    enum Phase: Equatable { case idle, checking, starting, loading, stopping, switching }

    private var running: Bool { status?.reachable == true }
    private var chatModels: [OllamaModel] { models.filter { $0.chat != false } }
    private var busy: Bool { phase != .idle && phase != .checking }
    private var selectedModel: OllamaModel? { chatModels.first { $0.name == selected } }

    var body: some View {
        Card(title: "Local AI", icon: "sparkles", fillHeight: true, plain: true) {
            statusRow
            if let detail = statusDetail {  // its own line, wrapped: the list of loaded models can be long
                Text(detail).font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if chatModels.isEmpty {
                Text(running ? "No chat models installed. In Terminal: `ollama pull qwen3.5:4b`."
                             : "Start the AI once to see your installed models.")
                    .font(.captionText).foregroundStyle(.secondary)
            } else {
                VStack(alignment: .leading, spacing: Space.sm) {
                    Text(running ? "Model" : "Model to launch").font(.captionText).foregroundStyle(.secondary)
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: Space.sm)], spacing: Space.sm) {
                        ForEach(chatModels) { tile($0) }
                    }
                }
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            Spacer(minLength: 0)
            powerButton
        }
        .task { await refresh() }
        .onReceive(NotificationCenter.default.publisher(for: .aiModelChanged)) { note in
            if let name = note.object as? String { selected = name }
            Task { await checkStatus() }
        }
    }

    // MARK: Pieces

    private var statusRow: some View {
        HStack(spacing: Space.sm) {
            Circle().fill(statusColor).frame(width: 8, height: 8)
            Text(statusTitle).font(.rowTitle)
            Spacer(minLength: Space.xs)
            if phase == .checking { ProgressView().controlSize(.small) }
            IconButton(icon: "arrow.clockwise", help: "Check again") { Task { await refresh() } }
                .disabled(busy || phase == .checking)
            IconButton(icon: "questionmark.circle", help: "How the AI runs") { help.toggle() }
                .popover(isPresented: $help, arrowEdge: .bottom) { helpText }
        }
    }

    private var statusColor: Color {
        switch phase {
        case .starting, .loading, .stopping, .switching: Theme.warning
        default: running ? (status?.modelAvailable == true ? Theme.success : Theme.warning) : Theme.textMuted
        }
    }

    private var statusTitle: String {
        switch phase {
        case .starting: "Starting…"
        case .loading: "Loading model…"
        case .stopping: "Stopping…"
        case .switching: "Switching…"
        default:
            if let status { !status.reachable ? (status.idle == true ? "Idle" : "Off") : status.modelAvailable ? "Running" : "Model missing" }
            else { "Checking…" }
        }
    }

    private var statusDetail: String? {
        guard phase == .idle else { return nil }
        if status?.idle == true { return "starts by itself when needed" }
        guard running else { return nil }
        let loaded = status?.loaded ?? []
        var text = loaded.isEmpty ? "loads on first message" : "in memory: " + loaded.map { name in
            chatModels.first { $0.name == name }.map(Self.title) ?? name
        }.joined(separator: ", ")
        if let s = status?.idleStopsInSeconds { text += " · idle mode quits it in \(max(1, (s + 59) / 60)) min if unused" }
        return text
    }

    private func tile(_ m: OllamaModel) -> some View {
        let isSelected = m.name == selected
        let inMemory = status?.loaded?.contains(m.name) == true
        return Button { Task { await choose(m.name) } } label: {
            VStack(alignment: .leading, spacing: Space.xs) {
                HStack(spacing: Space.sm) {
                    Image(systemName: Self.isLight(m) ? "leaf" : "brain")
                        .foregroundStyle(isSelected ? Theme.accent : .secondary)
                    Text(Self.title(m)).font(.label)
                    Spacer(minLength: 0)
                    Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(isSelected ? Theme.accent : Theme.textMuted)
                }
                Text(Self.isLight(m) ? "Faster, keeps the Mac cooler" : "Best for harder questions")
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(1)
                HStack(spacing: Space.sm) {
                    if let bytes = m.sizeBytes {
                        Text(ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file))
                    }
                    if inMemory {
                        Text("· in memory").foregroundStyle(Theme.success)
                    }
                }
                .font(.smallText).foregroundStyle(Theme.textMuted)
            }
            .padding(Space.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(isSelected ? Theme.selected : Theme.surfaceSecondary,
                        in: RoundedRectangle(cornerRadius: Radius.md, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Radius.md, style: .continuous)
                .strokeBorder(isSelected ? Theme.accent : Theme.border, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .disabled(busy)
        .help(isSelected ? "Selected" : "Use \(m.name)")
        .accessibilityLabel(Self.title(m))
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    @ViewBuilder private var powerButton: some View {
        let name = selectedModel.map(Self.title) ?? selected ?? "AI"
        if !OllamaControl.isLocal(ollamaURL) {
            Text("Ollama runs on another computer (\(ollamaURL ?? "")); start or stop it there.")
                .font(.captionText).foregroundStyle(.secondary)
        } else if busy {
            Button {} label: {
                HStack { ProgressView().controlSize(.small); Text(statusTitle) }.frame(maxWidth: .infinity)
            }
            .controlSize(.large).disabled(true)
        } else if running {
            Button(role: .destructive) { Task { await stop() } } label: {
                Label("Stop AI", systemImage: "stop.fill").frame(maxWidth: .infinity)
            }
            .controlSize(.large)
            .help("Quit Ollama and free the memory the model uses. Any reply being written stops.")
        } else {
            Button { Task { await start() } } label: {
                Label("Start \(name)", systemImage: "play.fill").frame(maxWidth: .infinity)
            }
            .primaryAction().controlSize(.large)
            .disabled(selected == nil && !chatModels.isEmpty)
            .help("Open Ollama in the background and load \(selected ?? "the model")")
        }
    }

    private var helpText: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Text("How the AI runs").font(.cardTitle)
            Text("proto_1’s AI runs in **Ollama**, a separate app on your Mac. **Start** opens it in the background and loads the model you picked; **Stop AI** quits it and frees the memory.")
            Text("**Light** models answer faster and keep the Mac cooler. **Full** models are better at long or tricky questions.")
            Text("**Starting by hand:** open **Ollama** from Applications, or run `ollama serve` in Terminal, then press ↻.")
            Text("**Another model:** `ollama pull <name>` in Terminal; it appears here after a check.")
            Text("**Not installed?** Download it from ollama.com/download.")
        }
        .font(.secondaryText)
        .textSelection(.enabled)
        .padding(Space.lg)
        .frame(width: 380, alignment: .leading)
    }

    // MARK: Labels

    static func isLight(_ m: OllamaModel) -> Bool { ModelSwitcher.size(m) < 6 }

    /// "Light · 4B" / "Full · 9B"
    static func title(_ m: OllamaModel) -> String { ModelSwitcher.short(m) }

    // MARK: Actions

    private func refresh() async {
        guard let api else { return }
        phase = .checking
        defer { if phase == .checking { phase = .idle } }
        async let s: AllSettings = api.get("/settings")
        async let m: [OllamaModel] = api.get("/ai/models")
        async let st: AIStatus = api.get("/ai/status")
        let settings = try? await s
        selected = settings?.ai.model
        ollamaURL = settings?.ai.ollamaUrl
        if let list = try? await m { models = list.sorted { ModelSwitcher.size($0) < ModelSwitcher.size($1) } }
        status = try? await st
    }

    private func checkStatus() async {
        status = try? await api?.get("/ai/status")
    }

    private func choose(_ name: String) async {
        guard let api, name != selected else { return }
        phase = .switching
        error = nil
        defer { phase = .idle }
        do {
            struct Body: Encodable { let model: String }
            let saved: AISettings = try await api.patch("/settings/ai", Body(model: name))
            selected = saved.model
            NotificationCenter.default.post(name: .aiModelChanged, object: saved.model)
            if running {  // already on: the old model was freed, load the new one so it's ready
                phase = .loading
                status = try await api.post("/ai/load", [String: String]())
            } else {
                await checkStatus()
            }
        } catch {
            self.error = "Couldn’t switch the model. Check that Ollama is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func start() async {
        guard let api else { return }
        error = nil
        phase = .starting
        defer { phase = .idle }
        do { try await OllamaControl.start() } catch {
            self.error = "Couldn’t start Ollama. Try opening it from Applications. (\(error.localizedDescription))"
            return
        }
        for _ in 0..<30 {
            try? await Task.sleep(for: .seconds(1))
            await checkStatus()
            if running { break }
        }
        guard running else {
            error = "Ollama didn’t respond within 30 seconds. Try opening it from Applications."
            return
        }
        if let list: [OllamaModel] = try? await api.get("/ai/models") {
            models = list.sorted { ModelSwitcher.size($0) < ModelSwitcher.size($1) }
        }
        phase = .loading
        do { status = try await api.post("/ai/load", [String: String]()) }
        catch { self.error = "Ollama started but couldn’t load the model. Press Start again, or pick another model. (\(error.localizedDescription))" }
    }

    private func stop() async {
        error = nil
        phase = .stopping
        defer { phase = .idle }
        await OllamaControl.stop()
        for _ in 0..<15 {
            try? await Task.sleep(for: .seconds(1))
            await checkStatus()
            if !running { return }
        }
        error = "Ollama is still running. Quit it from its menu-bar icon."
    }
}
