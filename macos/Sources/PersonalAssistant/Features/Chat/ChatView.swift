import AppKit
import SwiftUI

struct DisplayMessage: Identifiable, Equatable {
    let id: String
    var role: String
    var content: String
}

@MainActor
@Observable
final class ChatModel {
    var conversations: [Conversation] = []
    var selectedId: Int?
    var messages: [DisplayMessage] = []
    var streamingText = ""
    var isThinking = false
    var isStreaming = false
    var error: String?
    var aiStatus: AIStatus?

    private var streamTask: Task<Void, Never>?
    var api: APIClient?

    func loadConversations() async {
        guard let api else { return }
        do { conversations = try await api.get("/conversations") } catch { self.error = error.localizedDescription }
    }

    func checkAI() async {
        aiStatus = try? await api?.get("/ai/status")
    }

    func select(_ id: Int?) async {
        stop()
        selectedId = id
        messages = []
        guard let id, let api else { return }
        do {
            let detail: ConversationDetail = try await api.get("/conversations/\(id)")
            messages = detail.messages.map { DisplayMessage(id: "\($0.id)", role: $0.role, content: $0.content) }
        } catch { self.error = error.localizedDescription }
    }

    func newConversation() async {
        stop()
        selectedId = nil
        messages = []
    }

    func rename(_ conv: Conversation, to title: String) async {
        guard let api, !title.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        do {
            let _: Conversation = try await api.patch("/conversations/\(conv.id)", ["title": title])
            await loadConversations()
        } catch { self.error = error.localizedDescription }
    }

    func delete(_ conv: Conversation) async {
        guard let api else { return }
        do {
            try await api.delete("/conversations/\(conv.id)")
            if selectedId == conv.id { await newConversation() }
            await loadConversations()
        } catch { self.error = error.localizedDescription }
    }

    func send(_ text: String) {
        let content = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let api, !content.isEmpty, !isStreaming else { return }
        error = nil
        isStreaming = true
        streamingText = ""
        messages.append(DisplayMessage(id: UUID().uuidString, role: "user", content: content))

        streamTask = Task {
            do {
                let convId: Int
                if let id = selectedId {
                    convId = id
                } else {
                    let conv: Conversation = try await api.post("/conversations", [String: String]())
                    convId = conv.id
                    selectedId = conv.id
                }
                for try await event in api.streamMessage(conversationId: convId, content: content) {
                    switch event.type {
                    case "start": await loadConversations()
                    case "thinking": isThinking = true
                    case "delta":
                        isThinking = false
                        streamingText += event.content ?? ""
                    case "error": error = event.message
                    default: break
                    }
                }
            } catch is CancellationError {
            } catch let urlError as URLError where urlError.code == .cancelled {
            } catch {
                self.error = error.localizedDescription
            }
            finishStreaming()
        }
    }

    /// Stop generating. The backend keeps what was already written.
    func stop() {
        streamTask?.cancel()
        streamTask = nil
        if isStreaming { finishStreaming() }
    }

    private func finishStreaming() {
        if !streamingText.isEmpty {
            messages.append(DisplayMessage(id: UUID().uuidString, role: "assistant", content: streamingText))
        }
        streamingText = ""
        isStreaming = false
        isThinking = false
        Task { await loadConversations() }
    }
}

struct ChatView: View {
    @Environment(\.api) private var api
    @State private var model = ChatModel()
    @State private var renaming: Conversation?
    @State private var renameText = ""

    var body: some View {
        HSplitView {
            conversationList.frame(minWidth: 200, idealWidth: 240, maxWidth: 320)
            ChatPane(model: model).frame(minWidth: 480)
        }
        .navigationTitle("AI Assistant")
        .task {
            model.api = api
            await model.loadConversations()
            await model.checkAI()
        }
        .alert("Rename conversation", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField("Title", text: $renameText)
            Button("Rename") { if let c = renaming { Task { await model.rename(c, to: renameText) } } }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var conversationList: some View {
        VStack(spacing: 0) {
            Button { Task { await model.newConversation() } } label: {
                Label("New chat", systemImage: "plus.bubble").frame(maxWidth: .infinity, alignment: .leading)
            }
            .buttonStyle(.borderless).padding(10)
            Divider()
            List(selection: Binding(get: { model.selectedId }, set: { id in Task { await model.select(id) } })) {
                ForEach(model.conversations) { conv in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(conv.title).lineLimit(1)
                        Text(conv.updatedAt.relativeDue).font(.caption).foregroundStyle(.secondary)
                    }
                    .tag(conv.id)
                    .contextMenu {
                        Button("Rename…") { renameText = conv.title; renaming = conv }
                        Button("Delete", role: .destructive) { Task { await model.delete(conv) } }
                    }
                }
            }
            .listStyle(.sidebar)
        }
    }
}

private struct ChatPane: View {
    @Bindable var model: ChatModel
    @State private var draft = ""
    @FocusState private var inputFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            if let status = model.aiStatus, !status.reachable || !status.modelAvailable {
                ErrorBanner(message: status.error ?? "AI unavailable") { Task { await model.checkAI() } }
                    .padding([.horizontal, .top])
            }
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 18) {
                        if model.messages.isEmpty && !model.isStreaming { emptyState }
                        ForEach(model.messages) { MessageBubble(message: $0) }
                        if model.isStreaming {
                            if model.streamingText.isEmpty {
                                HStack(spacing: 8) {
                                    ProgressView().controlSize(.small)
                                    Text(model.isThinking ? "Thinking…" : "Waiting for the model…").foregroundStyle(.secondary)
                                }
                            } else {
                                MessageBubble(message: DisplayMessage(id: "streaming", role: "assistant", content: model.streamingText))
                            }
                        }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(20)
                    .frame(maxWidth: 820)
                    .frame(maxWidth: .infinity)
                }
                .onChange(of: model.streamingText) { proxy.scrollTo("bottom") }
                .onChange(of: model.messages) { proxy.scrollTo("bottom") }
            }
            if let error = model.error {
                ErrorBanner(message: error) { model.error = nil }.padding(.horizontal)
            }
            inputBar
        }
        .onAppear { inputFocused = true }
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("How can I help?").font(.title2.weight(.semibold))
            Text("Ask a question, plan your day, or work through study material. In this version the assistant can't read or change your tasks yet — that arrives in Phase 6.")
                .foregroundStyle(.secondary)
        }
        .padding(.top, 60)
    }

    private var inputBar: some View {
        HStack(alignment: .bottom, spacing: 8) {
            TextField("Message sudoAI…  (⏎ to send, ⌥⏎ for a new line)", text: $draft, axis: .vertical)
                .textFieldStyle(.plain)
                .lineLimit(1...8)
                .focused($inputFocused)
                .onSubmit(send)
                .padding(10)
                .background(.background.secondary, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(.separator.opacity(0.6)))
            if model.isStreaming {
                Button { model.stop() } label: { Image(systemName: "stop.circle.fill").font(.title2) }
                    .buttonStyle(.borderless).help("Stop generating")
            } else {
                Button(action: send) { Image(systemName: "arrow.up.circle.fill").font(.title2) }
                    .buttonStyle(.borderless)
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .help("Send")
            }
        }
        .padding(14)
        .frame(maxWidth: 860)
        .frame(maxWidth: .infinity)
    }

    private func send() {
        guard !model.isStreaming else { return }
        let text = draft
        draft = ""
        model.send(text)
    }
}

private struct MessageBubble: View {
    let message: DisplayMessage
    @State private var copied = false

    var body: some View {
        if message.role == "user" {
            HStack {
                Spacer(minLength: 80)
                Text(message.content)
                    .textSelection(.enabled)
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(Color.accentColor.opacity(0.18), in: RoundedRectangle(cornerRadius: 12))
            }
        } else {
            VStack(alignment: .leading, spacing: 6) {
                MarkdownView(text: message.content)
                if message.id != "streaming" {
                    Button(copied ? "Copied" : "Copy") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(message.content, forType: .string)
                        copied = true
                    }
                    .buttonStyle(.borderless).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}
