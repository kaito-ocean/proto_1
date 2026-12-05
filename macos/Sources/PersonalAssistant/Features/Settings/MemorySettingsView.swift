import SwiftUI

/// Settings → Memory: everything the assistant has been allowed to remember. Edit or delete anytime.
struct MemorySettingsSection: View {
    @Environment(\.api) private var api
    @State private var memories: [MemoryItem] = []
    @State private var newMemory = ""
    @State private var editing: Int?
    @State private var editText = ""
    @State private var error: String?
    @State private var forgetting: MemoryItem?
    @State private var loaded = false
    @State private var loadError: String?

    var body: some View {
        Section {
            if !loaded {
                if let loadError {
                    ErrorBanner(message: loadError, onRetry: { Task { await load() } })
                } else {
                    LoadingState(text: "Loading memories…")
                }
            } else if memories.isEmpty {
                Text("Nothing saved yet. When you tell the assistant a lasting preference, it can propose remembering it.")
                    .font(.secondaryText).foregroundStyle(.secondary)
            }
            ForEach(memories) { m in
                HStack {
                    if editing == m.id {
                        TextField("Memory", text: $editText)
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                            .onSubmit { Task { await save(m) } }
                        Button("Save") { Task { await save(m) } }
                            .disabled(editText.trimmingCharacters(in: .whitespaces).count < 3)
                        Button("Cancel") { editing = nil }.keyboardShortcut(.cancelAction)
                    } else {
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(m.content).fixedSize(horizontal: false, vertical: true)
                            Text(m.category).font(.captionText).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Button("Edit") { editing = m.id; editText = m.content }.buttonStyle(.borderless)
                            .accessibilityLabel("Edit memory: \(m.content)")
                        IconButton(icon: "trash", help: "Forget this memory", role: .destructive) { forgetting = m }
                    }
                }
            }
            HStack {
                TextField("New memory", text: $newMemory, prompt: Text("Add something to remember (e.g. “I study best before noon”)"))
                    .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                    .onSubmit { Task { await add() } }
                Button("Add") { Task { await add() } }.disabled(newMemory.trimmingCharacters(in: .whitespaces).count < 3)
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        } header: {
            Text("Memory")
        } footer: {
            Text("These are included with every chat so the assistant knows your preferences. They stay on this Mac.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .confirmDelete($forgetting, title: { "Forget “\($0.content.count > 60 ? String($0.content.prefix(60)) + "…" : $0.content)”?" },
                       message: "The assistant won’t know this any more. This can’t be undone.",
                       action: "Forget") { m in Task { await delete(m) } }
        .task { await load() }
    }

    private func load() async {
        guard let api else { return }
        do {
            memories = try await api.get("/memories")
            loaded = true
            loadError = nil
        } catch {
            if loaded { self.error = "Couldn’t refresh your memories. Try again in a moment. (\(error.localizedDescription))" }
            else { loadError = "Couldn’t load your memories. Try again in a moment. (\(error.localizedDescription))" }
        }
    }

    private func add() async {
        let text = newMemory.trimmingCharacters(in: .whitespaces)
        guard let api, text.count >= 3 else { return }
        do {
            let _: MemoryItem = try await api.post("/memories", ["content": text, "category": "general"])
            newMemory = ""
            await load()
        } catch { self.error = "Couldn’t add that memory. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func save(_ m: MemoryItem) async {
        do {
            let _: MemoryItem = try await api!.patch("/memories/\(m.id)", ["content": editText, "category": m.category])
            editing = nil
            await load()
        } catch { self.error = "Couldn’t save your edit. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func delete(_ m: MemoryItem) async {
        do { try await api?.delete("/memories/\(m.id)"); await load() }
        catch { self.error = "Couldn’t forget “\(m.content.prefix(40))”. Try again in a moment. (\(error.localizedDescription))" }
    }
}
