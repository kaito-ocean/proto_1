import SwiftUI

extension Notification.Name {
    /// Posted after the chat model changes, so every switcher and status view updates.
    static let aiModelChanged = Notification.Name("proto_1.aiModelChanged")
}

/// Switch between the installed chat models (e.g. the light 4B and the full 9B). Used in Settings, the AI
/// Assistant chat and the dashboard. The change applies right away; the backend frees the old model's memory.
struct ModelSwitcher: View {
    @Environment(\.api) private var api
    var showsLabel = false
    var onChange: ((String) -> Void)? = nil

    @State private var models: [OllamaModel] = []
    @State private var current: String?
    @State private var saving = false
    @State private var error: String?

    private var chatModels: [OllamaModel] { models.filter { $0.chat != false } }

    var body: some View {
        HStack(spacing: Space.sm) {
            if showsLabel { Text("Model") }
            if showsLabel { Spacer() }
            if saving { ProgressView().controlSize(.small) }
            if let current, !chatModels.isEmpty {
                let selection = Binding(get: { current }, set: { new in Task { await select(new) } })
                if chatModels.count <= 3 && chatModels.contains(where: { $0.name == current }) {
                    Picker("Model", selection: selection) {
                        ForEach(chatModels) { Text(Self.short($0)).tag($0.name) }
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                } else {
                    Picker("Model", selection: selection) {
                        if !chatModels.contains(where: { $0.name == current }) {
                            Text("\(current) (not installed)").tag(current)
                        }
                        ForEach(chatModels) { Text(Self.long($0)).tag($0.name) }
                    }
                    .labelsHidden().fixedSize()
                }
            } else if let current {
                Text(current).foregroundStyle(.secondary)
            }
        }
        .disabled(saving)
        .help(error ?? "Choose the AI model. Smaller models are faster and keep the Mac cooler; larger ones answer harder questions better.")
        .task { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .aiModelChanged)) { note in
            if let name = note.object as? String { current = name }
        }
    }

    /// "Light · 4B" / "Full · 9B" style label for the segmented control.
    static func short(_ m: OllamaModel) -> String {
        let tag = m.name.split(separator: ":").last.map(String.init)?.uppercased() ?? m.name
        let size = Self.size(m)
        guard size.isFinite else { return m.name }
        return (size < 6 ? "Light · " : "Full · ") + tag
    }

    static func long(_ m: OllamaModel) -> String {
        [m.name, m.parameterSize].compactMap { $0 }.joined(separator: " · ")
    }

    private func load() async {
        guard let api else { return }
        async let s: AllSettings = api.get("/settings")
        async let m: [OllamaModel] = api.get("/ai/models")
        current = (try? await s)?.ai.model
        models = ((try? await m) ?? []).sorted { (Self.size($0)) < (Self.size($1)) }
    }

    /// Billions of parameters, from Ollama's details or else the tag ("qwen3.5:4b" → 4).
    static func size(_ m: OllamaModel) -> Double {
        let tag = m.name.split(separator: ":").last.map(String.init) ?? ""
        let given = (m.parameterSize ?? "").isEmpty ? nil : m.parameterSize
        let text = given ?? (tag.lowercased().hasSuffix("b") ? tag : "")
        return Double(text.filter { $0.isNumber || $0 == "." }) ?? .infinity
    }

    private func select(_ name: String) async {
        guard let api, name != current else { return }
        saving = true
        defer { saving = false }
        do {
            struct Body: Encodable { let model: String }
            let saved: AISettings = try await api.patch("/settings/ai", Body(model: name))
            current = saved.model
            error = nil
            onChange?(saved.model)
            NotificationCenter.default.post(name: .aiModelChanged, object: saved.model)
        } catch {
            self.error = "Couldn't switch: \(error.localizedDescription)"
        }
    }
}
