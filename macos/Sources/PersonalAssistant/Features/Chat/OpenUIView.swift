import AppKit
import Charts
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

struct OpenUINode: Codable, Sendable, Hashable {
    var type: String
    var props: OpenUIProps
    var children: [OpenUINode]
}

struct OpenUIProps: Codable, Sendable, Hashable {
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
    // Phase 2: tables and charts
    var columns: [OpenUIColumn]?
    var rows: [[String]]?
    var labels: [String]?
    var series: [OpenUISeries]?
    var values: [Double]?
    var xLabel: String?
    var yLabel: String?
}

struct OpenUIColumn: Codable, Sendable, Hashable {
    var label: String
    var type: String  // text, number, date, percent, currency
    var isNumeric: Bool { ["number", "percent", "currency"].contains(type) }
}

struct OpenUISeries: Codable, Sendable, Hashable {
    var name: String
    var values: [Double?]
}

struct OpenUIAction: Codable, Sendable, Hashable {
    struct Args: Codable, Sendable, Hashable {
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
    /// nil where there's no chat to ask (Dashboard, Agent): buttons that only ask the AI are hidden there.
    var ask: (@MainActor @Sendable (String) -> Void)?
    var openSection: @MainActor @Sendable (SidebarItem) -> Void = { _ in }
    var conversationId: Int?
}

private struct OpenUIContextKey: EnvironmentKey { static let defaultValue = OpenUIContext() }
private struct OpenUIPictureKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    var openUI: OpenUIContext {
        get { self[OpenUIContextKey.self] }
        set { self[OpenUIContextKey.self] = newValue }
    }
    /// Drawn as a picture (Telegram): no buttons, since nothing can be tapped.
    var openUIPicture: Bool {
        get { self[OpenUIPictureKey.self] }
        set { self[OpenUIPictureKey.self] = newValue }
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
    /// Still arriving: an unclosed block shows "Building a card…". Once finished, an unclosed block (the model
    /// forgot the closing fence) is drawn with what's there instead of waiting forever.
    var streaming = false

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
                        if closed || !streaming {
                            OpenUIBlock(source: source, quietOnFailure: hasText)
                        } else {
                            OpenUIPlaceholder()
                        }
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
        .frame(maxWidth: Layout.readingWidth, alignment: .leading)
        .cardBackground()
        .accessibilityElement(children: .combine)
    }
}

// MARK: One block

/// Drawn cards, so scrolling back through a chat doesn't ask the backend again. A changed task makes new keys
/// (tasksVersion), so old entries are dropped once there are too many.
@MainActor
private enum OpenUICache {
    private static var results: [String: OpenUIResult] = [:]
    static func get(_ key: String) -> OpenUIResult? { results[key] }
    static func put(_ key: String, _ r: OpenUIResult) {
        if results.count >= 200 { results.removeAll(keepingCapacity: true) }
        results[key] = r
    }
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
                    .frame(maxWidth: Layout.readingWidth, alignment: .leading)
            } else if result != nil || failed {
                if !quietOnFailure {
                    // The reason is shown (in brackets, like other errors), not hidden in a tooltip.
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Label("This part of the reply couldn’t be shown as a card."
                              + (result?.errors.first.map { " (\($0))" } ?? ""), systemImage: "rectangle.dashed")
                            .font(.captionText).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        if failed {  // the request failed (not the card itself): it can simply be asked again
                            Button("Try Again") { failed = false; Task { await load() } }
                                .tertiaryAction().font(.captionText)
                        }
                    }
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
        if let cached = OpenUICache.get(key) { result = cached; return }
        guard let api else { failed = true; return }
        do {
            let r: OpenUIResult = try await api.post("/openui/render", ["source": source])
            OpenUICache.put(key, r)
            result = r
        } catch is CancellationError {
        } catch { failed = true }
    }
}

// MARK: Components

struct OpenUINodeView: View {
    let node: OpenUINode
    @Environment(\.openUIPicture) private var picture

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
            if picture {
                EmptyView()
            } else if node.props.direction == "column" {
                VStack(alignment: .leading, spacing: Space.sm) { children }
            } else {
                FlowLayout(spacing: Space.sm) { children }
            }
        case "Button": OpenUIButton(label: node.props.label ?? "", actions: node.props.action ?? [],
                                    primary: node.props.variant == "primary")
        case "TaskCard": if let t = node.props.task { OpenUITaskCard(task: t) }
        case "EventCard": if let e = node.props.event { OpenUIEventCard(item: e) }
        case "Checklist": OpenUIChecklist(title: node.props.title ?? "Checklist", items: node.props.items ?? [])
        case "Table": OpenUITable(columns: node.props.columns ?? [], rows: node.props.rows ?? [])
        case "BarChart", "LineChart":
            OpenUIXYChart(line: node.type == "LineChart", labels: node.props.labels ?? [],
                          series: node.props.series ?? [], stacked: node.props.variant == "stacked",
                          xLabel: node.props.xLabel, yLabel: node.props.yLabel)
        case "PieChart": OpenUIPieChart(title: node.props.title, labels: node.props.labels ?? [], values: node.props.values ?? [])
        default: EmptyView()
        }
    }

    private var children: some View {
        ForEach(Array(node.children.enumerated()), id: \.offset) { OpenUINodeView(node: $0.element) }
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
            case "ToAssistant": if let m = step.args.message { context.ask?(m) }
            case "OpenUrl":
                if let s = step.args.url, let url = URL(string: s), ["http", "https"].contains(url.scheme) {
                    NSWorkspace.shared.open(url)
                }
            case "OpenTask": context.openSection(.tasks)
            case "OpenCalendar": context.openSection(.schedule)
            default:
                guard let api else { return "Couldn’t reach proto_1’s backend. Try again in a moment." }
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
                    return "Couldn’t do that. Try again in a moment. (\(error.localizedDescription))"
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
        if context.ask == nil && !actions.isEmpty && actions.allSatisfy({ $0.name == "ToAssistant" }) {
            EmptyView()  // nobody to ask here
        } else {
            button
        }
    }

    private var button: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Group {
                if primary {
                    Button(label) { tap() }.primaryAction()
                } else {
                    Button(label) { tap() }.secondaryAction()
                }
            }
            .disabled(busy || actions.isEmpty)
            if let note { NoteText(note) }
        }
        .confirmationDialog(question ?? "", isPresented: $asking) {
            Button(label.isEmpty ? "Confirm" : label) { Task { await go() } }  // names the action, not "Yes"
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
    @Environment(\.openUIPicture) private var picture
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
                .accessibilityLabel(done ? "Done" : "Not done")
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(task.title).font(.rowTitle).strikethrough(done).lineLimit(2).help(task.title)
                HStack(spacing: Space.sm) {
                    if let due = task.dueAt {
                        // Overdue: red and a different icon, and VoiceOver says it (colour isn't the only signal).
                        Label(dueText(due), systemImage: isOverdue(due) ? "calendar.badge.exclamationmark" : "calendar")
                            .foregroundStyle(isOverdue(due) ? Theme.danger : .secondary)
                            .accessibilityLabel(isOverdue(due) ? "Overdue, due \(dueText(due))" : "Due \(dueText(due))")
                    }
                    PriorityBadge(priority: task.priority)
                    if task.timerStartedAt != nil { StatusBadge(text: "Timer on", color: Theme.info, icon: "timer") }
                }
                .font(.captionText)
                if let note { NoteText(note) }
            }
            Spacer(minLength: Space.sm)
            if !done && !picture {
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
            if !picture {
                IconButton(icon: "arrow.up.forward.square", help: "Open the To-Do List") { context.openSection(.tasks) }
            }
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
        .confirmationDialog(confirming?.confirm ?? "", isPresented: Binding(get: { confirming != nil },
                                                                             set: { if !$0 { confirming = nil } })) {
            Button(confirming?.name == "StartTimer" ? "Start Timer" : "Mark as Done") {
                if let a = confirming {
                    Task { note = await OpenUIActionRunner(api: api, context: context, events: events).run([a]) }
                }
            }
            Button("Cancel", role: .cancel) {}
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
    @Environment(\.openUIPicture) private var picture
    @Environment(\.openUI) private var context

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            Capsule().fill(EventColor.forTitle(item.title)).frame(width: Space.xs).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(item.title).font(.rowTitle).lineLimit(2).help(item.title)
                Text(when + (item.location.map { " · \($0)" } ?? ""))
                    .font(.captionText).foregroundStyle(.secondary).lineLimit(2)
            }
            Spacer(minLength: Space.sm)
            if !picture {
                IconButton(icon: "calendar", help: "Open the Calendar") { context.openSection(.schedule) }
            }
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
    @Environment(\.openUIPicture) private var picture
    @Environment(\.api) private var api
    @Environment(\.openUI) private var context
    @Environment(DataEvents.self) private var events
    @AppStorage("openuiChecklists") private var stored: String = "{}"  // ticks, kept across restarts
    @State private var asking = false
    @State private var note: String?

    private var key: String { String((title + items.joined(separator: "|")).stableHash) }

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
                    .accessibilityLabel("\(ticked.count) of \(items.count) done")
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
                .buttonStyle(.press)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(item)
                .accessibilityValue(ticked.contains(i) ? "Done" : "Not done")
                .accessibilityAddTraits(.isToggle)
            }
            if !picture {
                HStack {
                    Button { asking = true } label: { Label("Add to To-Do List", systemImage: "plus") }
                        .secondaryAction()
                        .disabled(remaining.isEmpty)
                    if let note { NoteText(note) }
                }
                .padding(.top, Space.xs)
            }
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
        .confirmationDialog(Text("Add ^[\(remaining.count) task](inflect: true) to your To-Do List?"),
                            isPresented: $asking) {
            Button("Add Tasks") { Task { await add() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(remaining.prefix(6).joined(separator: "\n") + (remaining.count > 6 ? "\n\(remaining.count - 6) more" : ""))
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
        } catch { note = "Couldn’t add the tasks. Try again in a moment. (\(error.localizedDescription))" }
    }
}

// MARK: Tables and charts (phase 2)

/// A real grid: bold header, a line under each row, numbers right-aligned; scrolls sideways only when very wide.
private struct OpenUITable: View {
    let columns: [OpenUIColumn]
    let rows: [[String]]

    var body: some View {
        ViewThatFits(in: .horizontal) {
            grid
            ScrollView(.horizontal) { grid }  // the scroll bar is the cue that more columns are off to the side
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
    }

    private var grid: some View {
            Grid(alignment: .leading, horizontalSpacing: Space.lg, verticalSpacing: Space.sm) {
                GridRow {
                    ForEach(Array(columns.enumerated()), id: \.offset) { _, c in
                        Text(c.label).font(.captionText.weight(.semibold)).foregroundStyle(.secondary)
                            .gridColumnAlignment(c.isNumeric ? .trailing : .leading)
                    }
                }
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    Divider().gridCellUnsizedAxes(.horizontal)
                    GridRow {
                        ForEach(Array(columns.enumerated()), id: \.offset) { i, c in
                            Text(i < row.count ? row[i] : "")
                                .font(c.isNumeric ? .bodyText.monospacedDigit() : .bodyText)
                                .fontWeight(i == 0 ? .medium : .regular)
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: 240, alignment: c.isNumeric ? .trailing : .leading)
                        }
                    }
                }
            }
            .textSelection(.enabled)
            .padding(Space.md)
    }
}

/// Bar (grouped or stacked) or line chart. Colours come from the data palette, one per series.
private struct OpenUIXYChart: View {
    let line: Bool
    let labels: [String]
    let series: [OpenUISeries]
    let stacked: Bool
    let xLabel: String?
    let yLabel: String?

    private struct Point: Identifiable {
        let id: String
        let label: String
        let series: String
        let value: Double
    }

    private var points: [Point] {
        series.flatMap { s in
            labels.enumerated().compactMap { i, l in
                guard i < s.values.count, let v = s.values[i] else { return nil }
                return Point(id: "\(s.name)|\(i)", label: l, series: s.name, value: v)
            }
        }
    }

    private var names: [String] { series.map(\.name) }

    /// Counts (whole numbers) get whole-number axis steps: no "1.5 tasks".
    private var wholeStep: Double? {
        let values = points.map(\.value)
        guard !values.isEmpty, values.allSatisfy({ $0 == $0.rounded() }) else { return nil }
        let top = stacked ? Dictionary(grouping: points, by: \.label).values.map { $0.reduce(0) { $0 + $1.value } }.max() ?? 0
                          : values.max() ?? 0
        return top <= 4 ? 1 : top <= 10 ? 2 : nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Chart(points) { p in
                if line {
                    LineMark(x: .value(xLabel ?? "Label", p.label), y: .value(yLabel ?? "Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                        .interpolationMethod(.monotone)
                    PointMark(x: .value(xLabel ?? "Label", p.label), y: .value(yLabel ?? "Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                } else if stacked || series.count == 1 {
                    BarMark(x: .value(xLabel ?? "Label", p.label), y: .value(yLabel ?? "Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                } else {
                    BarMark(x: .value(xLabel ?? "Label", p.label), y: .value(yLabel ?? "Value", p.value))
                        .foregroundStyle(by: .value("Series", p.series))
                        .position(by: .value("Series", p.series))
                }
            }
            .chartForegroundStyleScale(domain: names, range: names.indices.map { EventColor.series($0) })
            .chartXScale(domain: labels)
            .chartYAxis {
                if let step = wholeStep {
                    AxisMarks(position: .leading, values: .stride(by: step))
                } else {
                    AxisMarks(position: .leading, values: .automatic(desiredCount: 4))
                }
            }
            .modifier(AxisTitles(x: xLabel, y: yLabel))
            .chartLegend(series.count > 1 ? .visible : .hidden)
            .chartLegend(position: .bottom, alignment: .leading)
            .frame(height: 180)
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
    }
}

/// Axis titles only when given (an empty title still takes room).
private struct AxisTitles: ViewModifier {
    let x: String?
    let y: String?

    func body(content: Content) -> some View {
        switch (x, y) {
        case let (x?, y?): content.chartXAxisLabel(x).chartYAxisLabel(y)
        case let (x?, nil): content.chartXAxisLabel(x)
        case let (nil, y?): content.chartYAxisLabel(y)
        case (nil, nil): content
        }
    }
}

/// Shares of a whole: a donut with a legend that lists each part's value and percentage.
private struct OpenUIPieChart: View {
    let title: String?
    let labels: [String]
    let values: [Double]

    private var total: Double { values.reduce(0, +) }
    private var parts: [(label: String, value: Double, n: Int)] {
        labels.enumerated().map { i, l in (l, i < values.count ? values[i] : 0, i) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            if let title { Text(title).font(.cardTitle) }
            HStack(alignment: .center, spacing: Space.lg) {
                Chart(parts, id: \.n) { p in
                    SectorMark(angle: .value("Value", p.value), innerRadius: .ratio(0.58), angularInset: 1)
                        .foregroundStyle(by: .value("Part", p.label))
                }
                .chartForegroundStyleScale(domain: labels, range: labels.indices.map { EventColor.series($0) })
                .chartLegend(.hidden)
                .frame(width: 130, height: 130)
                .accessibilityHidden(true)  // the list beside it reads out every part
                VStack(alignment: .leading, spacing: Space.xs) {
                    ForEach(parts, id: \.n) { p in
                        HStack(spacing: Space.sm) {
                            Circle().fill(EventColor.series(p.n)).frame(width: Space.sm, height: Space.sm)
                            Text(p.label).lineLimit(1).help(p.label)
                            Spacer(minLength: Space.sm)
                            Text(number(p.value)).monospacedDigit()
                            Text(total > 0 ? "\(Int((p.value / total * 100).rounded()))%" : "–")
                                .monospacedDigit().foregroundStyle(.secondary).frame(minWidth: 36, alignment: .trailing)
                        }
                        .font(.secondaryText)
                        .accessibilityElement(children: .combine)
                    }
                }
                .frame(maxWidth: 280)
            }
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardBackground()
    }

    private func number(_ v: Double) -> String { v.formatted(.number.precision(.fractionLength(0...1))) }
}

/// The short result under an interactive card's button ("Added 3 tasks", or what went wrong). VoiceOver reads it out
/// when it appears, since it shows up away from where the button was pressed.
private struct NoteText: View {
    let text: String
    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text).font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            .onAppear { AccessibilityNotification.Announcement(text).post() }
            .onChange(of: text) { AccessibilityNotification.Announcement(text).post() }
    }
}
