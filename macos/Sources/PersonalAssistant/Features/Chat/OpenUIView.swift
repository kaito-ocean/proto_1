import AppKit
import SwiftUI

// Interactive replies (OpenUI Lang, github.com/thesysdev/openui). The model writes ```openui-lang blocks inside
// its reply; the backend checks each block and fills in real task/event data (POST /openui/render); this file
// draws the result with the app's own components. Buttons that change data ask first, then call /openui/action.

// MARK: Models

struct OpenUIResult: Decodable, Sendable {
    var ok: Bool
    var tree: OpenUINode?
    var errors: [String]
}

struct OpenUINode: Decodable, Sendable, Identifiable {
    var type: String
    var props: OpenUIProps
    var children: [OpenUINode]
    let id = UUID()

    private enum CodingKeys: String, CodingKey { case type, props, children }
}

struct OpenUIProps: Decodable, Sendable {
    var text: String?
    var size: String?
    var direction: String?
    var label: String?
    var variant: String?
    var action: [OpenUIAction]?
    var task: TaskItem?
    var event: ScheduleItem?
    var title: String?
    var items: [String]?
}

struct OpenUIAction: Decodable, Sendable, Hashable {
    struct Args: Decodable, Sendable, Hashable {
        var message: String?
        var url: String?
        var taskId: Int?
        var date: String?
        var title: String?
        var due: String?
    }
    var name: String
    var args: Args
    var confirm: String?
    var changesData: Bool?
}

/// What the buttons can do in this place (the chat: ask the AI, switch tabs, and which conversation to log to).
struct OpenUIContext: Sendable {
    var ask: @MainActor @Sendable (String) -> Void = { _ in }
    var openSection: @MainActor @Sendable (SidebarItem) -> Void = { _ in }
    var conversationId: Int?
}

private struct OpenUIContextKey: EnvironmentKey { static let defaultValue = OpenUIContext() }
extension EnvironmentValues {
    var openUI: OpenUIContext {
        get { self[OpenUIContextKey.self] }
        set { self[OpenUIContextKey.self] = newValue }
    }
}

// MARK: Reply = text + UI blocks

enum ReplyParts {
    enum Part: Identifiable {
        case text(String)
        case ui(source: String, closed: Bool)
        var id: String {
            switch self {
            case .text(let t): "t\(t.hashValue)"
            case .ui(let s, let c): "u\(s.hashValue)\(c)"
            }
        }
    }

    /// Split at ```openui-lang fences (also ```openui). An unclosed fence at the end (still streaming) is `closed: false`.
    static func split(_ text: String) -> [Part] {
        var parts: [Part] = []
        var rest = Substring(text)
        while let open = rest.range(of: "```openui") {
            let before = rest[..<open.lowerBound]
            if !before.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { parts.append(.text(String(before))) }
            var afterTag = rest[open.upperBound...]
            if afterTag.hasPrefix("-lang") { afterTag = afterTag.dropFirst(5) }
            guard let nl = afterTag.firstIndex(of: "\n") else {
                parts.append(.ui(source: "", closed: false)); return parts
            }
            let body = afterTag[afterTag.index(after: nl)...]
            if let close = body.range(of: "```") {
                parts.append(.ui(source: String(body[..<close.lowerBound]), closed: true))
                rest = body[close.upperBound...]
            } else {
                parts.append(.ui(source: String(body), closed: false)); return parts
            }
        }
        if !rest.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { parts.append(.text(String(rest))) }
        return parts
    }

    static func hasUI(_ text: String) -> Bool { text.contains("```openui") }

    /// The reply without its UI blocks (for Copy).
    static func plainText(_ text: String) -> String {
        split(text).compactMap { if case .text(let t) = $0 { t.trimmingCharacters(in: .whitespacesAndNewlines) } else { nil } }
            .joined(separator: "\n\n")
    }
}

/// A whole assistant reply: Markdown text with interactive blocks where the model wrote OpenUI Lang.
struct ReplyView: View {
    let text: String

    var body: some View {
        if !ReplyParts.hasUI(text) {
            MarkdownView(text: text)
        } else {
            let parts = ReplyParts.split(text)
            let hasText = parts.contains { if case .text = $0 { true } else { false } }
            VStack(alignment: .leading, spacing: Space.md) {
                ForEach(parts) { part in
                    switch part {
                    case .text(let t): MarkdownView(text: t)
                    case .ui(let source, let closed):
                        if closed { OpenUIBlock(source: source, quietOnFailure: hasText) } else { OpenUIPlaceholder() }
                    }
                }
            }
        }
    }
}

private struct OpenUIPlaceholder: View {
    var body: some View {
        HStack(spacing: Space.sm) {
            ProgressView().controlSize(.small)
            Text("Building a card…").font(.captionText).foregroundStyle(.secondary)
        }
        .padding(Space.md)
        .frame(maxWidth: 520, alignment: .leading)
        .cardBackground()
    }
}

// MARK: One block

@MainActor
private enum OpenUICache {
    static var results: [String: OpenUIResult] = [:]
}

private struct OpenUIBlock: View {
    let source: String
    /// The reply has text too: if this block can't be drawn, leave it out (the text still answers).
    var quietOnFailure = false
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var result: OpenUIResult?
    @State private var failed = false

    var body: some View {
        Group {
            if let tree = result?.tree, result?.ok == true {
                OpenUINodeView(node: tree)
                    .frame(maxWidth: 560, alignment: .leading)
            } else if result != nil || failed {
                if !quietOnFailure {
                Label("This part of the reply couldn't be shown as a card.", systemImage: "rectangle.dashed")
                    .font(.captionText).foregroundStyle(.secondary)
                    .help((result?.errors ?? []).prefix(5).joined(separator: "\n"))
                }
            } else {
                OpenUIPlaceholder()
            }
        }
        // Re-checked when tasks change, so a card shows the task's current state (e.g. just completed).
        .task(id: "\(source.hashValue)-\(events.tasksVersion)") { await load() }
    }

    private func load() async {
        let key = "\(source.hashValue)-\(events.tasksVersion)"
        if let cached = OpenUICache.results[key] { result = cached; return }
        guard let api else { return }
        do {
            let r: OpenUIResult = try await api.post("/openui/render", ["source": source])
            OpenUICache.results[key] = r
            result = r
        } catch is CancellationError {
        } catch { failed = true }
    }
}

// MARK: Components

struct OpenUINodeView: View {
    let node: OpenUINode

    var body: some View {
        switch node.type {
        case "Stack":
            if node.props.direction == "row" {
                HStack(alignment: .top, spacing: Space.sm) { children }
            } else {
                VStack(alignment: .leading, spacing: Space.sm) { children }
            }
        case "Card":
            VStack(alignment: .leading, spacing: Space.sm) { children }
                .padding(Space.md)
                .frame(maxWidth: .infinity, alignment: .leading)
                .cardBackground()
        case "TextContent": textContent
        case "Buttons":
            if node.props.direction == "column" {
                VStack(alignment: .leading, spacing: Space.sm) { children }
            } else {
                FlowLayout(spacing: Space.sm) { children }
            }
        case "Button": OpenUIButton(label: node.props.label ?? "", actions: node.props.action ?? [],
                                    primary: node.props.variant == "primary")
        case "TaskCard": if let t = node.props.task { OpenUITaskCard(task: t) }
        case "EventCard": if let e = node.props.event { OpenUIEventCard(item: e) }
        case "Checklist": OpenUIChecklist(title: node.props.title ?? "Checklist", items: node.props.items ?? [])
        default: EmptyView()
        }
    }

    private var children: some View {
        ForEach(node.children) { OpenUINodeView(node: $0) }
    }

    private var textContent: some View {
        let text = node.props.text ?? ""
        return Group {
            switch node.props.size {
            case "large-heavy": Text(text).font(.cardTitle)
            case "large": Text(text).font(.rowTitle)
            case "small": Text(text).font(.captionText).foregroundStyle(.secondary)
            default: Text(text)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .textSelection(.enabled)
    }
}

/// Runs a button's actions in order. Anything that changes data asks first (the backend re-checks it).
@MainActor
struct OpenUIActionRunner {
    let api: APIClient?
    let context: OpenUIContext
    let events: DataEvents

    /// Returns a message to show (what happened, or what went wrong), or nil.
    func run(_ steps: [OpenUIAction]) async -> String? {
        var note: String?
        for step in steps {
            switch step.name {
            case "ToAssistant": if let m = step.args.message { context.ask(m) }
            case "OpenUrl":
                if let s = step.args.url, let url = URL(string: s), ["http", "https"].contains(url.scheme) {
                    NSWorkspace.shared.open(url)
                }
            case "OpenTask": context.openSection(.tasks)
            case "OpenCalendar": context.openSection(.schedule)
            default:
                guard let api else { return "Not connected." }
                var args: [String: JSONValue] = [:]
                if let id = step.args.taskId { args["taskId"] = .int(id) }
                if let t = step.args.title { args["title"] = .string(t) }
                if let d = step.args.due { args["due"] = .string(d) }
                do {
                    let r: OpenUIActionResult = try await api.post("/openui/action", OpenUIActionBody(
                        name: step.name, args: args, conversationId: context.conversationId))
                    note = r.summary
                    events.tasksChanged()
                } catch {
                    return "Couldn't do that: \(error.localizedDescription)"
                }
            }
        }
        return note
    }
}

struct OpenUIActionBody: Encodable {
    var name: String
    var args: [String: JSONValue]
    var conversationId: Int?
}

struct OpenUIActionResult: Decodable { var ok: Bool; var summary: String }

private struct OpenUIButton: View {
    let label: String
    let actions: [OpenUIAction]
    let primary: Bool
    @Environment(\.api) private var api
    @Environment(\.openUI) private var context
    @Environment(DataEvents.self) private var events
    @State private var asking = false
    @State private var busy = false
    @State private var note: String?

    private var question: String? {
        let qs = actions.compactMap(\.confirm)
        return qs.isEmpty ? nil : qs.joined(separator: " ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Group {
                if primary {
                    Button(label) { tap() }.primaryAction()
                } else {
                    Button(label) { tap() }.secondaryAction()
                }
            }
            .disabled(busy || actions.isEmpty)
            if let note { Text(note).font(.caption).foregroundStyle(.secondary) }
        }
        .confirmationDialog(question ?? "", isPresented: $asking) {
            Button("Yes") { Task { await go() } }
            Button("Cancel", role: .cancel) {}
        }
    }

    private func tap() {
        if question != nil { asking = true } else { Task { await go() } }
    }

    private func go() async {
        busy = true
        defer { busy = false }
        note = await OpenUIActionRunner(api: api, context: context, events: events).run(actions)
    }
}

private struct OpenUITaskCard: View {
    let task: TaskItem
    @Environment(\.api) private var api
    @Environment(\.openUI) private var context
    @Environment(DataEvents.self) private var events
    @State private var confirming: OpenUIAction?
    @State private var note: String?

    private var done: Bool { task.status == .completed }

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            Image(systemName: done ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(done ? Theme.success : .secondary)
                .font(.title3)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(task.title).font(.rowTitle).strikethrough(done).lineLimit(2)
                HStack(spacing: Space.sm) {
                    if let due = task.dueAt {
                        Label(dueText(due), systemImage: "calendar").foregroundStyle(isOverdue(due) ? Theme.danger : .secondary)
                    }
                    StatusBadge(text: task.priority.label, color: priorityColor)
                    if task.timerStartedAt != nil { StatusBadge(text: "Timer on", color: Theme.info, icon: "timer") }
                }
                .font(.captionText)
                if let note { Text(note).font(.caption).foregroundStyle(.secondary) }
            }
            Spacer(minLength: Space.sm)
            if !done {
                IconButton(icon: "play.fill", help: "Start the timer") {
                    confirming = OpenUIAction(name: "StartTimer", args: .init(taskId: task.id),
                                              confirm: "Start the timer for “\(task.title)”?", changesData: true)
                }
                .disabled(task.timerStartedAt != nil)
                IconButton(icon: "checkmark", help: "Mark as done") {
                    confirming = OpenUIAction(name: "CompleteTask", args: .init(taskId: task.id),
                                              confirm: "Mark “\(task.title)” as done?", changesData: true)
                }
            }
            IconButton(icon: "arrow.up.forward.square", help: "Open the To-Do List") { context.openSection(.tasks) }
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
        .confirmationDialog(confirming?.confirm ?? "", isPresented: Binding(get: { confirming != nil },
                                                                             set: { if !$0 { confirming = nil } })) {
            Button("Yes") {
                if let a = confirming {
                    Task { note = await OpenUIActionRunner(api: api, context: context, events: events).run([a]) }
                }
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var priorityColor: Color {
        switch task.priority {
        case .urgent: Theme.danger
        case .high: Theme.warning
        case .medium: Theme.info
        case .low: Theme.textMuted
        }
    }

    private func isOverdue(_ due: Date) -> Bool { !done && due < .now }

    private func dueText(_ due: Date) -> String {
        let day = AppTime.calendar.isDateInToday(due) ? "Today" : AppTime.calendar.isDateInTomorrow(due) ? "Tomorrow"
            : AppTime.date(due, weekday: true)
        return task.dueHasTime == false ? day : "\(day), \(AppTime.time(due))"
    }
}

private struct OpenUIEventCard: View {
    let item: ScheduleItem
    @Environment(\.openUI) private var context

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            Capsule().fill(EventColor.forTitle(item.title)).frame(width: 4)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(item.title).font(.rowTitle).lineLimit(2)
                Text(when + (item.location.map { " · \($0)" } ?? ""))
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: Space.sm)
            IconButton(icon: "calendar", help: "Open the Calendar") { context.openSection(.schedule) }
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
    }

    private var when: String {
        let day = AppTime.calendar.isDateInToday(item.startAt) ? "Today" : AppTime.calendar.isDateInTomorrow(item.startAt)
            ? "Tomorrow" : AppTime.date(item.startAt, weekday: true)
        if item.allDay == true { return "\(day) · all day" }
        return "\(day), \(AppTime.time(item.startAt)) – \(AppTime.time(item.endAt))"
    }
}

private struct OpenUIChecklist: View {
    let title: String
    let items: [String]
    @Environment(\.api) private var api
    @Environment(\.openUI) private var context
    @Environment(DataEvents.self) private var events
    @AppStorage("openuiChecklists") private var stored: String = "{}"  // ticks, kept across restarts
    @State private var asking = false
    @State private var note: String?

    private var key: String { String((title + items.joined(separator: "|")).hashValue) }

    private var ticked: Set<Int> {
        let all = (try? JSONDecoder().decode([String: [Int]].self, from: Data(stored.utf8))) ?? [:]
        return Set(all[key] ?? [])
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            HStack {
                Text(title).font(.cardTitle)
                Spacer()
                Text("\(ticked.count)/\(items.count)").font(.captionText.monospacedDigit()).foregroundStyle(.secondary)
            }
            ForEach(Array(items.enumerated()), id: \.offset) { i, item in
                Button { toggle(i) } label: {
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Image(systemName: ticked.contains(i) ? "checkmark.square.fill" : "square")
                            .foregroundStyle(ticked.contains(i) ? Theme.success : .secondary)
                        Text(item).strikethrough(ticked.contains(i)).foregroundStyle(ticked.contains(i) ? .secondary : .primary)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .buttonStyle(.plain)
            }
            HStack {
                Button { asking = true } label: { Label("Add to To-Do List", systemImage: "plus") }
                    .secondaryAction()
                    .disabled(remaining.isEmpty)
                if let note { Text(note).font(.caption).foregroundStyle(.secondary) }
            }
            .padding(.top, Space.xs)
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
        .confirmationDialog("Add \(remaining.count) task\(remaining.count == 1 ? "" : "s") to your To-Do List?",
                            isPresented: $asking) {
            Button("Add") { Task { await add() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(remaining.prefix(6).joined(separator: "\n") + (remaining.count > 6 ? "\n…" : ""))
        }
    }

    /// Items not ticked yet (ticked ones are already done).
    private var remaining: [String] { items.enumerated().filter { !ticked.contains($0.offset) }.map(\.element) }

    private func toggle(_ i: Int) {
        var all = (try? JSONDecoder().decode([String: [Int]].self, from: Data(stored.utf8))) ?? [:]
        var set = Set(all[key] ?? [])
        if set.contains(i) { set.remove(i) } else { set.insert(i) }
        all[key] = Array(set).sorted()
        if let data = try? JSONEncoder().encode(all) { stored = String(decoding: data, as: UTF8.self) }
    }

    private func add() async {
        guard let api else { return }
        do {
            let r: OpenUIActionResult = try await api.post("/openui/action", OpenUIActionBody(
                name: "AddTasks", args: ["titles": .array(remaining.map { .string($0) })],
                conversationId: context.conversationId))
            note = r.summary
            events.tasksChanged()
        } catch { note = "Couldn't add them: \(error.localizedDescription)" }
    }
}
