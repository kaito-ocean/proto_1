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

    var body: some View {
        Section {
            if memories.isEmpty {
                Text("Nothing saved yet. When you tell the assistant a lasting preference, it can propose remembering it.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            ForEach(memories) { m in
                HStack {
                    if editing == m.id {
                        TextField("Memory", text: $editText)
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(maxWidth: .infinity)
                            .onSubmit { Task { await save(m) } }
                        Button("Save") { Task { await save(m) } }
                        Button("Cancel") { editing = nil }
                    } else {
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(m.content)
                            Text(m.category).font(.caption2).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Button("Edit") { editing = m.id; editText = m.content }.buttonStyle(.borderless)
                        Button(role: .destructive) { forgetting = m } label: { Image(systemName: "trash") }
                            .buttonStyle(.borderless).help("Forget this").accessibilityLabel("Forget this memory")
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
                .font(.caption).foregroundStyle(.secondary)
        }
        .confirmDelete($forgetting, title: { _ in "Forget this memory?" },
                       message: "The assistant won't know this any more.") { m in Task { await delete(m) } }
        .task { await load() }
    }

    private func load() async {
        memories = (try? await api?.get("/memories")) ?? []
    }

    private func add() async {
        let text = newMemory.trimmingCharacters(in: .whitespaces)
        guard let api, text.count >= 3 else { return }
        do {
            let _: MemoryItem = try await api.post("/memories", ["content": text, "category": "general"])
            newMemory = ""
            await load()
        } catch { self.error = error.localizedDescription }
    }

    private func save(_ m: MemoryItem) async {
        do {
            let _: MemoryItem = try await api!.patch("/memories/\(m.id)", ["content": editText, "category": m.category])
            editing = nil
            await load()
        } catch { self.error = error.localizedDescription }
    }

    private func delete(_ m: MemoryItem) async {
        do { try await api?.delete("/memories/\(m.id)"); await load() } catch { self.error = error.localizedDescription }
    }
}
