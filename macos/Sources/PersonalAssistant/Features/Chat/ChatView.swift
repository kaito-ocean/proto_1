import AppKit
import SwiftUI

struct DisplayMessage: Identifiable, Equatable {
    let id: String
    var role: String
    var content: String
    var turn: Int?  // id of the user message that started this turn
    var createdAt: Date = .now
}

/// "10:42 PM" today, "Yesterday 10:42 PM", otherwise "Nov 27, 10:42 PM".
enum ChatTime {
    static func text(_ d: Date) -> String {
        let cal = AppTime.calendar
        if cal.isDateInToday(d) { return AppTime.time(d) }
        if cal.isDateInYesterday(d) { return "Yesterday " + AppTime.time(d) }
        return AppTime.date(d, year: !cal.isDate(d, equalTo: .now, toGranularity: .year)) + ", " + AppTime.time(d)
    }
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
            var last: Date?
            messages = detail.messages.map { m in
                // A new block starts at your message, at an assistant proposal, or when the assistant writes on its
                // own later on (check-ins, briefings), so each gets its own time.
                let gap = last.map { m.createdAt.timeIntervalSince($0) > 600 } ?? true
                if m.role == "user" || (m.role == "assistant" && (ownTurns.contains(m.id) || gap)) { turn = m.id }
                last = m.createdAt
                return DisplayMessage(id: "\(m.id)", role: m.role, content: m.content, turn: turn, createdAt: m.createdAt)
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
        if aiStatus?.idle == true { aiStatus?.idle = nil; aiStatus?.reachable = true; aiStatus?.modelAvailable = true }  // waking up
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
        Task { await checkAI() }  // a reply may have just woken the AI from idle: update the banner now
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

    /// One user message, or everything the assistant said in one turn (merged into one block, one Copy button)
    /// followed by the changes it proposed.
    struct Row: Identifiable {
        enum Kind { case user(DisplayMessage), assistant(text: String, actionIds: [Int]) }
        let id: String
        let kind: Kind
        var date: Date? = nil
    }

    var rows: [Row] {
        var out: [Row] = []
        var i = 0
        while i < messages.count {
            let m = messages[i]
            if m.role == "user" {
                out.append(Row(id: m.id, kind: .user(m), date: m.createdAt))
                i += 1
                // A turn where the assistant only proposed changes (no text) still shows its cards.
                let next = i < messages.count ? messages[i] : nil
                if let turn = m.turn, next == nil || next?.role == "user", !(isStreaming && turn == streamingTurn) {
                    let ids = actions.filter { $0.messageId == turn }.map(\.id)
                    if !ids.isEmpty { out.append(Row(id: "a-\(m.id)", kind: .assistant(text: "", actionIds: ids))) }
                }
                continue
            }
            var parts: [String] = []
            let turn = m.turn
            let first = m.id
            while i < messages.count, messages[i].role != "user", messages[i].turn == turn {
                let t = messages[i].content.trimmingCharacters(in: .whitespacesAndNewlines)
                if !t.isEmpty { parts.append(t) }
                i += 1
            }
            let ids = (turn == nil || (isStreaming && turn == streamingTurn)) ? [] : actions.filter { $0.messageId == turn }.map(\.id)
            out.append(Row(id: first, kind: .assistant(text: parts.joined(separator: "\n\n"), actionIds: ids), date: m.createdAt))
        }
        return out
    }

    func action(_ id: Int) -> ActionItem? { actions.first { $0.id == id } }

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
    @State private var search = ""
    @State private var hovered: Int?
    @State private var deletingConv: Conversation?
    /// Switches the sidebar (buttons in interactive replies: "Open the To-Do List", "Open the Calendar").
    var openSection: @MainActor @Sendable (SidebarItem) -> Void = { _ in }

    var body: some View {
        HSplitView {
            conversationList.frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)
            ChatPane(model: model).frame(minWidth: 480)
                .environment(\.openUI, OpenUIContext(
                    ask: { [model] text in if !model.isStreaming { model.send(text) } },
                    openSection: openSection, conversationId: model.selectedId))
        }
        .navigationTitle("AI Assistant")
        .confirmDelete($deletingConv, title: { "Delete the chat “\($0.title)”?" },
                       message: "Its messages are deleted. Changes it made to your data stay.") { c in Task { await model.delete(c) } }
        .task {
            model.api = api
            model.onDataChanged = { events.tasksChanged() }
            await model.loadConversations()
            // Live status while this page is open: Ollama may wake (Telegram, a scheduled task) or go idle.
            while !Task.isCancelled {
                await model.checkAI()
                await Poll.wait(15)
            }
        }
        .alert("Rename conversation", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField("Title", text: $renameText)
            Button("Rename") { if let c = renaming { Task { await model.rename(c, to: renameText) } } }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var filtered: [Conversation] {
        let q = search.trimmingCharacters(in: .whitespaces).lowercased()
        return q.isEmpty ? model.conversations : model.conversations.filter { $0.title.lowercased().contains(q) }
    }

    /// Today / Yesterday / Previous 7 days / Older.
    private var groups: [(String, [Conversation])] {
        let cal = AppTime.calendar
        let weekAgo = cal.date(byAdding: .day, value: -7, to: cal.startOfDay(for: .now))!
        var buckets: [(String, [Conversation])] = [("Today", []), ("Yesterday", []), ("Previous 7 days", []), ("Older", [])]
        for c in filtered {
            let k = cal.isDateInToday(c.updatedAt) ? 0 : cal.isDateInYesterday(c.updatedAt) ? 1 : c.updatedAt >= weekAgo ? 2 : 3
            buckets[k].1.append(c)
        }
        return buckets.filter { !$0.1.isEmpty }
    }

    private var conversationList: some View {
        VStack(spacing: 0) {
            SearchField(prompt: "Search chats", text: $search)
                .padding(.horizontal, Space.md).padding(.top, Space.md).padding(.bottom, Space.xs)
            List {
                if filtered.isEmpty {
                    Text(search.isEmpty ? "No chats yet." : "No matching chats.").foregroundStyle(.secondary)
                }
                ForEach(groups, id: \.0) { title, convs in
                    Section(title) {
                        ForEach(convs) { conv in
                            HStack(spacing: Space.sm) {
                                VStack(alignment: .leading, spacing: Space.xxs) {
                                    Text(conv.title).lineLimit(1)
                                    Text(AppTime.time(conv.updatedAt)).font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer(minLength: 0)
                                if hovered == conv.id {
                                    Menu {
                                        Button("Rename…") { renameText = conv.title; renaming = conv }
                                        Button("Delete…", role: .destructive) { deletingConv = conv }
                                    } label: { Image(systemName: "ellipsis") }
                                    .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                                    .help("Chat actions").accessibilityLabel("Actions for \(conv.title)")
                                }
                            }
                            .selectableRow(model.selectedId == conv.id) { Task { await model.select(conv.id) } }
                            .onHover { hovered = $0 ? conv.id : (hovered == conv.id ? nil : hovered) }
                            .contextMenu {
                                Button("Rename…") { renameText = conv.title; renaming = conv }
                                Button("Delete…", role: .destructive) { deletingConv = conv }
                            }
                        }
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
            HStack {
                Spacer()
                ModelSwitcher { _ in Task { await model.checkAI() } }
            }
            .padding(.horizontal, Space.lg).padding(.top, Space.sm)
            if let status = model.aiStatus, status.idle == true {
                // Idle mode: not a problem. It starts by itself when you send a message.
                Label("The local AI is idle. It starts by itself when you send a message (the first reply takes a few seconds longer).",
                      systemImage: "moon.zzz")
                    .font(.captionText).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding([.horizontal, .top])
            } else if let status = model.aiStatus, !status.reachable || !status.modelAvailable {
                ErrorBanner(message: status.error ?? "AI unavailable") { Task { await model.checkAI() } }
                    .padding([.horizontal, .top])
            }
            ScrollViewReader { proxy in
                ScrollView {
                    // Lazy, so a long chat only builds the messages on screen. The finished messages and the reply
                    // still arriving are separate views: a new word redraws only the live reply.
                    LazyVStack(alignment: .leading, spacing: Space.xl) {
                        if model.messages.isEmpty && !model.isStreaming { emptyState }
                        Transcript(model: model)
                        LiveReply(model: model, proxy: proxy)
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(.horizontal, Space.xxl).padding(.vertical, Space.xl)
                    .frame(maxWidth: 860)
                    .frame(maxWidth: .infinity)
                }
                .onChange(of: model.messages) { proxy.scrollTo("bottom") }
                .onChange(of: model.actions) { proxy.scrollTo("bottom") }
            }
            if let error = model.error {
                ErrorBanner(message: error) { model.error = nil }.padding(.horizontal).padding(.bottom, Space.sm)
            }
            inputBar
        }
        .onAppear { inputFocused = true }
    }

    private var emptyState: some View {
        VStack(spacing: Space.lg) {
            Image(systemName: "sparkles").font(.system(size: 34)).foregroundStyle(Theme.accent)
                .frame(width: 64, height: 64).background(Theme.accent.opacity(0.12), in: Circle())
            VStack(spacing: Space.sm) {
                Text("How can I help?").font(.title2.weight(.semibold))
                Text("I can look up your tasks, calendar, courses, notes and habits, and propose changes. Nothing changes until you press Confirm.")
                    .foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 460)
            }
            LazyVGrid(columns: [GridItem(.flexible(), spacing: Space.md), GridItem(.flexible(), spacing: Space.md)], spacing: Space.md) {
                suggestion("What's on my plate today?", "sun.max")
                suggestion("When am I free this week for 2 hours?", "clock")
                suggestion("I went to the gym and studied for two hours", "flame")
                suggestion("Summarize my latest notes and make 10 flashcards", "rectangle.stack")
            }
            .frame(maxWidth: 560)
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 70)
    }

    private func suggestion(_ text: String, _ icon: String) -> some View {
        Button { model.send(text) } label: {
            HStack(alignment: .top, spacing: Space.md) {
                Image(systemName: icon).foregroundStyle(Theme.accent).frame(width: 18)
                Text(text).multilineTextAlignment(.leading).foregroundStyle(.primary)
                Spacer(minLength: 0)
            }
            .padding(Space.md)
            .frame(maxWidth: .infinity, minHeight: 58, alignment: .topLeading)
            .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: Radius.md))
            .overlay(RoundedRectangle(cornerRadius: Radius.md).strokeBorder(Theme.line))
            .contentShape(RoundedRectangle(cornerRadius: Radius.md))
        }
        .buttonStyle(.plain)
    }

    private var inputBar: some View {
        VStack(spacing: 0) {
            ThemeLine()
            inputRow
                .padding(.horizontal, Space.lg)
                .padding(.vertical, (BottomBar.height - 1 - inputHeight) / 2)  // one-line box: same height as the other bars
                .frame(maxWidth: 860)
                .frame(maxWidth: .infinity, minHeight: BottomBar.height - 1)
        }
        .background(Theme.background)
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: Space.sm) {
            TextField("Message sudoAI…", text: $draft, axis: .vertical)
                .textFieldStyle(.plain)
                .lineLimit(1...8)
                .focused($inputFocused)
                .onSubmit(send)
                .padding(.leading, Space.lg).padding(.vertical, Space.md)
                .frame(minHeight: inputHeight)
            if model.isStreaming {
                Button { model.stop() } label: { sendIcon("stop.circle.fill") }
                    .buttonStyle(.borderless).help("Stop generating")
            } else {
                Button(action: send) { sendIcon("arrow.up.circle.fill") }
                    .buttonStyle(.borderless)
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .help("Send (⏎) · new line: ⌥⏎")
            }
        }
        .background(Theme.surfaceSecondary, in: RoundedRectangle(cornerRadius: Radius.lg))
        .overlay(RoundedRectangle(cornerRadius: Radius.lg).strokeBorder(inputFocused ? Theme.accent.opacity(0.6) : Theme.line))
    }

    private func sendIcon(_ name: String) -> some View {
        Image(systemName: name)
            .resizable().scaledToFit()
            .frame(width: 26, height: 26)
            .frame(width: 36, height: inputHeight)
    }

    private let inputHeight: CGFloat = 38

    private func send() {
        guard !model.isStreaming else { return }
        let text = draft
        draft = ""
        model.send(text)
    }
}

private struct AssistantAvatar: View {
    var body: some View {
        Image(systemName: "sparkles").font(.system(size: 13, weight: .semibold)).foregroundStyle(Theme.onAccent)
            .frame(width: 26, height: 26)
            .background(LinearGradient(colors: [Theme.accent, EventColor.purple], startPoint: .topLeading, endPoint: .bottomTrailing),
                        in: Circle())
    }
}

/// The finished messages. Reads only messages and actions, so it isn't redrawn for each new word of a reply.
private struct Transcript: View {
    let model: ChatModel

    var body: some View {
        ForEach(model.rows) { row in
            switch row.kind {
            case .user(let m): UserBubble(text: m.content, date: m.createdAt)
            case .assistant(let text, let ids): AssistantBlock(text: text, actionIds: ids, model: model, date: row.date)
            }
        }
    }
}

/// The reply still arriving, with what the assistant looked up so far. Keeps the chat scrolled to the bottom.
private struct LiveReply: View {
    let model: ChatModel
    let proxy: ScrollViewProxy

    var body: some View {
        if model.isStreaming {
            HStack(alignment: .top, spacing: Space.md) {
                AssistantAvatar()
                VStack(alignment: .leading, spacing: Space.sm) {
                    if !model.activity.isEmpty {
                        FlowChips(items: model.activity.map { ($0.label, $0.ok) })
                    }
                    if model.streamingText.isEmpty {
                        HStack(spacing: Space.sm) {
                            TypingDots()
                            Text(model.isThinking ? "Thinking…" : model.activity.isEmpty ? "Waiting for the model…" : "Working…")
                                .font(.callout).foregroundStyle(.secondary)
                        }
                        .padding(.top, Space.xs)
                    } else {
                        ReplyView(text: model.streamingText, streaming: true)
                    }
                    ForEach(model.liveActions) { a in ActionCard(actionId: a.id, model: model) }
                }
                Spacer(minLength: 0)
            }
            .onChange(of: model.streamingText) { proxy.scrollTo("bottom") }
        }
    }
}

private struct UserBubble: View {
    let text: String
    var date: Date? = nil

    var body: some View {
        VStack(alignment: .trailing, spacing: Space.xs) {
            HStack {
                Spacer(minLength: 120)
                Text(text)
                    .textSelection(.enabled)
                    .foregroundStyle(Theme.onAccent)
                    .padding(.horizontal, Space.lg).padding(.vertical, Space.sm)
                    .background(Theme.accent, in: RoundedRectangle(cornerRadius: Layout.radius, style: .continuous))
            }
            if let date { Text(ChatTime.text(date)).font(.caption2).foregroundStyle(.tertiary).padding(.trailing, Space.sm) }
        }
    }
}

/// Everything the assistant said in one turn, with one Copy button, then its proposed changes.
private struct AssistantBlock: View {
    let text: String
    let actionIds: [Int]
    let model: ChatModel
    var date: Date? = nil
    @State private var copied = false
    @State private var hovering = false
    @FocusState private var copyFocused: Bool

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            AssistantAvatar()
            VStack(alignment: .leading, spacing: Space.md) {
                if let date {
                    Text(ChatTime.text(date)).font(.caption2).foregroundStyle(.tertiary)
                        .help(date.formatted(date: .complete, time: .shortened))
                        .padding(.bottom, -6)
                }
                if !text.isEmpty {
                    ReplyView(text: text)
                    HStack(spacing: Space.md) {
                        Button(action: copy) {
                            Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc")
                        }
                        .buttonStyle(.borderless)
                        .font(.caption).foregroundStyle(.secondary)
                        .focused($copyFocused)
                    }
                    .opacity(hovering || copied || copyFocused ? 1 : 0.0)  // shown on hover, or when Tab reaches it
                }
                ForEach(actionIds, id: \.self) { ActionCard(actionId: $0, model: model) }
            }
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .onHover { hovering = $0 }
        .accessibilityAction(named: "Copy reply") { if !text.isEmpty { copy() } }
    }

    private func copy() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(ReplyParts.plainText(text), forType: .string)
        copied = true
        Task { try? await Task.sleep(for: .seconds(1.5)); copied = false }
    }
}

/// What the assistant looked up while answering.
private struct FlowChips: View {
    let items: [(String, Bool)]

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, it in
                Label(it.0, systemImage: it.1 ? "checkmark.circle" : "exclamationmark.circle")
                    .font(.caption)
                    .foregroundStyle(it.1 ? Color.secondary : Theme.warning)
                    .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
                    .background(Color.secondary.opacity(0.1), in: Capsule())
            }
        }
    }
}

private struct TypingDots: View {
    @State private var phase = 0

    var body: some View {
        HStack(spacing: Space.xs) {
            ForEach(0..<3) { i in
                Circle().fill(Color.secondary).frame(width: 6, height: 6)
                    .opacity(phase == i ? 1 : 0.3)
            }
        }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(350))
                phase = (phase + 1) % 3
            }
        }
    }
}

/// A change the assistant proposed. Nothing happens until Confirm. Reads its status from the model,
/// so it turns green (or grey) the moment the change is done.
private struct ActionCard: View {
    let actionId: Int
    let model: ChatModel
    @State private var working = false

    var body: some View {
        if let action = model.action(actionId) {
            HStack(alignment: .center, spacing: Space.md) {
                Image(systemName: icon(action)).font(.title3).foregroundStyle(color(action))
                    .contentTransition(.symbolEffect(.replace))
                VStack(alignment: .leading, spacing: Space.xs) {
                    Text(action.summary).fixedSize(horizontal: false, vertical: true)
                        .strikethrough(action.status == "rejected", color: .secondary)
                    switch action.status {
                    case "pending": Text(action.destructive ? "Needs your OK · can't be undone" : "Needs your OK")
                            .font(.caption).foregroundStyle(.secondary)
                    case "executed": Text("Done").font(.caption.weight(.semibold)).foregroundStyle(Theme.success)
                    case "rejected": Text("Cancelled — nothing was changed").font(.caption).foregroundStyle(.secondary)
                    default: Text("Failed: \(action.error ?? "unknown error")").font(.caption).foregroundStyle(Theme.danger)
                    }
                }
                Spacer(minLength: 8)
                if action.status == "pending" {
                    if working { ProgressView().controlSize(.small) }
                    Button("Cancel") { run(action, false) }.disabled(working)
                    Button(action.destructive ? "Delete" : "Confirm") { run(action, true) }
                        .primaryAction()
                        .tint(action.destructive ? Theme.danger : .accentColor)
                        .disabled(working)
                }
            }
            .padding(Space.md)
            .background(color(action).opacity(0.1), in: RoundedRectangle(cornerRadius: Radius.md))
            .overlay(RoundedRectangle(cornerRadius: Radius.md).strokeBorder(color(action).opacity(action.status == "pending" ? 0.55 : 0.3)))
            .animation(.easeInOut(duration: 0.25), value: action.status)
        }
    }

    private func color(_ a: ActionItem) -> Color {
        switch a.status {
        case "executed": Theme.success
        case "failed": Theme.danger
        case "rejected": Theme.textMuted
        default: a.destructive ? Theme.danger : .accentColor
        }
    }

    private func icon(_ a: ActionItem) -> String {
        switch a.status {
        case "executed": "checkmark.circle.fill"
        case "failed": "xmark.octagon.fill"
        case "rejected": "minus.circle"
        default: a.destructive ? "trash" : "hand.raised"
        }
    }

    private func run(_ action: ActionItem, _ confirm: Bool) {
        working = true
        Task {
            await model.resolve(action, confirm: confirm)
            working = false
        }
    }
}
