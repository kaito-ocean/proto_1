import AppKit
import SwiftUI

struct DisplayMessage: Identifiable, Equatable {
    let id: String
    var role: String
    var content: String
    var turn: Int?  // id of the user message that started this turn
}

@MainActor
@Observable
final class ChatModel {
    var conversations: [Conversation] = []
    var selectedId: Int?
    var messages: [DisplayMessage] = []
    var actions: [ActionItem] = []
    var streamingText = ""
    var activity: [(label: String, ok: Bool)] = []  // what the assistant looked up during this reply
    var streamingTurn: Int?
    var isThinking = false
    var isStreaming = false
    var error: String?
    var aiStatus: AIStatus?
    var onDataChanged: (() -> Void)?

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
        actions = []
        guard let id, let api else { return }
        do {
            let detail: ConversationDetail = try await api.get("/conversations/\(id)")
            var turn: Int?
            // Proposals the background assistant made on its own are attached to its own message (no user turn).
            let ownTurns = Set((detail.actions ?? []).compactMap(\.messageId))
            messages = detail.messages.map { m in
                if m.role == "user" || (m.role == "assistant" && ownTurns.contains(m.id)) { turn = m.id }
                return DisplayMessage(id: "\(m.id)", role: m.role, content: m.content, turn: turn)
            }
            actions = detail.actions ?? []
        } catch { self.error = error.localizedDescription }
    }

    func newConversation() async {
        stop()
        selectedId = nil
        messages = []
        actions = []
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
        activity = []
        streamingTurn = nil
        let localId = UUID().uuidString
        messages.append(DisplayMessage(id: localId, role: "user", content: content, turn: nil))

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
                    case "start":
                        streamingTurn = event.userMessageId
                        if let i = messages.firstIndex(where: { $0.id == localId }) { messages[i].turn = event.userMessageId }
                        await loadConversations()
                    case "thinking": isThinking = true
                    case "delta":
                        isThinking = false
                        streamingText += event.content ?? ""
                    case "tool":
                        activity.append((event.label ?? event.name ?? "lookup", event.status != "error"))
                    case "action":
                        if let a = event.action, !actions.contains(where: { $0.id == a.id }) { actions.append(a) }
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
            messages.append(DisplayMessage(id: UUID().uuidString, role: "assistant", content: streamingText, turn: streamingTurn))
        }
        streamingText = ""
        isStreaming = false
        isThinking = false
        streamingTurn = nil
        Task { await loadConversations() }
    }

    func resolve(_ action: ActionItem, confirm: Bool) async {
        guard let api else { return }
        do {
            let updated: ActionItem = try await api.post("/actions/\(action.id)/\(confirm ? "confirm" : "reject")",
                                                         [String: String]())
            if let i = actions.firstIndex(where: { $0.id == action.id }) { actions[i] = updated }
            if updated.status == "executed" { onDataChanged?() }
        } catch { self.error = error.localizedDescription }
    }

    /// Actions shown after a message: only after the last message of its turn.
    func actions(after index: Int) -> [ActionItem] {
        let m = messages[index]
        guard let turn = m.turn, turn != streamingTurn || !isStreaming else { return [] }
        let next = index + 1 < messages.count ? messages[index + 1] : nil
        guard next == nil || next?.turn != turn else { return [] }
        return actions.filter { $0.messageId == turn }
    }

    var liveActions: [ActionItem] {
        guard isStreaming, let t = streamingTurn else { return [] }
        return actions.filter { $0.messageId == t }
    }
}

struct ChatView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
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
            model.onDataChanged = { events.tasksChanged() }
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
            .listStyle(.sidebar).themedScroll()
            .safeAreaInset(edge: .bottom, spacing: 0) {
                BottomBarButton(title: "New chat", icon: "plus.bubble",
                                shortcut: KeyboardShortcut("n", modifiers: [.command, .shift]),
                                help: "New chat (⇧⌘N)") { Task { await model.newConversation() } }
            }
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
                    LazyVStack(alignment: .leading, spacing: 16) {
                        if model.messages.isEmpty && !model.isStreaming { emptyState }
                        ForEach(Array(model.messages.enumerated()), id: \.element.id) { i, m in
                            MessageBubble(message: m)
                            ForEach(model.actions(after: i)) { a in ActionCard(action: a, model: model) }
                        }
                        if model.isStreaming { live }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(20)
                    .frame(maxWidth: 820)
                    .frame(maxWidth: .infinity)
                }
                .onChange(of: model.streamingText) { proxy.scrollTo("bottom") }
                .onChange(of: model.messages) { proxy.scrollTo("bottom") }
                .onChange(of: model.actions) { proxy.scrollTo("bottom") }
            }
            if let error = model.error {
                ErrorBanner(message: error) { model.error = nil }.padding(.horizontal).padding(.bottom, 8)
            }
            inputBar
        }
        .onAppear { inputFocused = true }
    }

    @ViewBuilder private var live: some View {
        if !model.activity.isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(Array(model.activity.enumerated()), id: \.offset) { _, a in
                    Label(a.label, systemImage: a.ok ? "magnifyingglass" : "exclamationmark.circle")
                        .font(.caption).foregroundStyle(a.ok ? Color.secondary : Color.orange)
                }
            }
        }
        if model.streamingText.isEmpty {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text(model.isThinking ? "Thinking…" : model.activity.isEmpty ? "Waiting for the model…" : "Working…")
                    .foregroundStyle(.secondary)
            }
        } else {
            MessageBubble(message: DisplayMessage(id: "streaming", role: "assistant", content: model.streamingText, turn: nil))
        }
        ForEach(model.liveActions) { a in ActionCard(action: a, model: model) }
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("How can I help?").font(.title2.weight(.semibold))
            Text("I can look up your tasks, schedule, courses, notes and habits, and propose changes. Nothing changes until you press Confirm.")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 6) {
                ForEach(["What's on my plate today?", "Remind me to study finance tomorrow at 10 AM",
                         "I went to the gym and studied for two hours", "Summarize my latest notes and make 10 flashcards"], id: \.self) { s in
                    Button { model.send(s) } label: { Label(s, systemImage: "text.bubble") }
                        .buttonStyle(.link)
                }
            }
        }
        .padding(.top, 50)
    }

    private var inputBar: some View {
        VStack(spacing: 0) {
            ThemeLine()
            inputRow
                .padding(.horizontal, 14)
                .padding(.vertical, (BottomBar.height - 1 - inputHeight) / 2)  // one-line box: same height as the other bars
                .frame(maxWidth: 860)
                .frame(maxWidth: .infinity, minHeight: BottomBar.height - 1)
        }
        .background(Theme.background)
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: 8) {
            TextField("Message sudoAI…  (⏎ to send, ⌥⏎ for a new line)", text: $draft, axis: .vertical)
                .textFieldStyle(.plain)
                .lineLimit(1...8)
                .focused($inputFocused)
                .onSubmit(send)
                .padding(.horizontal, 12).padding(.vertical, 10)
                .frame(minHeight: inputHeight)
                .background(Theme.background, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.line))
            if model.isStreaming {
                Button { model.stop() } label: { sendIcon("stop.circle.fill") }
                    .buttonStyle(.borderless).help("Stop generating")
            } else {
                Button(action: send) { sendIcon("arrow.up.circle.fill") }
                    .buttonStyle(.borderless)
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .help("Send (⏎)")
            }
        }
    }

    /// Same height as a one-line message box, so the button lines up with it (and with the last line when it grows).
    private func sendIcon(_ name: String) -> some View {
        Image(systemName: name)
            .resizable().scaledToFit()
            .frame(width: 30, height: 30)
            .frame(width: 38, height: inputHeight)
    }

    private let inputHeight: CGFloat = 38

    private func send() {
        guard !model.isStreaming else { return }
        let text = draft
        draft = ""
        model.send(text)
    }
}

/// A change the assistant proposed. Nothing happens until Confirm.
private struct ActionCard: View {
    let action: ActionItem
    let model: ChatModel
    @State private var working = false

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon).font(.title3).foregroundStyle(color)
            VStack(alignment: .leading, spacing: 6) {
                Text(action.summary).fixedSize(horizontal: false, vertical: true)
                switch action.status {
                case "pending":
                    HStack {
                        Button(action.destructive ? "Delete" : "Confirm") { run(true) }
                            .buttonStyle(.borderedProminent)
                            .tint(action.destructive ? .red : .accentColor)
                            .disabled(working)
                        Button("Cancel") { run(false) }.disabled(working)
                        if working { ProgressView().controlSize(.small) }
                    }
                case "executed": Text("Done").font(.caption).foregroundStyle(.green)
                case "rejected": Text("Cancelled — nothing was changed").font(.caption).foregroundStyle(.secondary)
                default: Text("Failed: \(action.error ?? "unknown error")").font(.caption).foregroundStyle(.red)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(12)
        .background(color.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(color.opacity(action.status == "pending" ? 0.5 : 0.2)))
    }

    private var color: Color {
        switch action.status {
        case "executed": .green
        case "failed": .red
        case "rejected": .gray
        default: action.destructive ? .red : .accentColor
        }
    }

    private var icon: String {
        switch action.status {
        case "executed": "checkmark.circle.fill"
        case "failed": "xmark.octagon.fill"
        case "rejected": "minus.circle"
        default: action.destructive ? "trash" : "hand.raised"
        }
    }

    private func run(_ confirm: Bool) {
        working = true
        Task {
            await model.resolve(action, confirm: confirm)
            working = false
        }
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
