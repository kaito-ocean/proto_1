import SwiftUI

/// Fast capture. Type naturally ("Finance homework tomorrow 5pm !high #university every week"); what was understood
/// shows underneath. Enter adds, Esc cancels, Tab moves between fields.
struct QuickAddPopover: View {
    @Bindable var store: TodoStore
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var notes = ""
    @State private var parsed: ParsedTask?
    @State private var due: Date?
    @State private var dueHasTime = false
    @State private var pickingDate = false
    @State private var priority: Priority?
    @State private var projectId: Int??
    @State private var saving = false
    @State private var error: String?
    @FocusState private var focus: Field?
    enum Field { case title, notes }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            Text("New To-Do").font(.cardTitle).accessibilityAddTraits(.isHeader)
            TextField("Task", text: $text, prompt: Text("e.g. Essay draft tomorrow 5pm !high #university"))
                .textFieldStyle(.roundedBorder)
                .focused($focus, equals: .title)
                .onSubmit { Task { await add() } }
            TextField("Notes", text: $notes, prompt: Text("Notes (optional)"), axis: .vertical)
                .textFieldStyle(.roundedBorder)
                .lineLimit(1...4)
                .focused($focus, equals: .notes)
            understood
            HStack(spacing: Space.sm) {
                dateMenu
                Picker(selection: $priority) {
                    Text(parsed?.priority.map { "\($0.label) (from text)" } ?? "Normal").tag(Priority?.none)
                    Divider()
                    ForEach(Priority.allCases.reversed()) { Text($0.label).tag(Priority?.some($0)) }
                } label: { Image(systemName: "flag") }
                    .fixedSize().help("Priority").accessibilityLabel("Priority")
                Picker(selection: $projectId) {
                    Text(defaultProjectName).tag(Int??.none)
                    Divider()
                    Text("Inbox").tag(Int??.some(nil))
                    ForEach(store.projects) { Text($0.name).tag(Int??.some($0.id)) }
                } label: { Image(systemName: "folder") }
                    .fixedSize().help("Project").accessibilityLabel("Project")
                Spacer(minLength: 0)
            }
            .controlSize(.small)
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await add() } })
            }
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction).fixedSize()
                Button { Task { await add() } } label: { LoadingLabel(title: "Add", loading: saving) }
                    .primaryAction().fixedSize()
                    .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty || saving)
            }
            Text("Tip: dates (today, fri, dec 5, in 2 weeks), times (5pm, 17:30), !high or !!, #project or #tag, “every week”.")
                .font(.captionText).foregroundStyle(Theme.textMuted).fixedSize(horizontal: false, vertical: true)
        }
        .padding(Layout.cardPadding)
        .frame(width: SheetWidth.form)
        .onAppear {
            // the popover window becomes key a moment after it appears; focus the field once it has
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { focus = .title }
        }
        .onExitCommand { dismiss() }
        .task(id: text) { await preview() }
    }

    private var defaultProjectName: String {
        if let p = parsed?.project { return "\(p) (from text)" }
        if let pid = store.place.projectId, let p = store.project(pid) { return p.name }
        return "Inbox"
    }

    @ViewBuilder private var understood: some View {
        if let p = parsed, p.title != text.trimmingCharacters(in: .whitespaces) || p.dueAt != nil {
            // Wraps onto more lines instead of running past the popover's edge when a lot was understood.
            // Neutral chips (the icons say what each is); only the priority keeps its colour.
            FlowLayout(spacing: Space.xs) {
                Image(systemName: "sparkles").foregroundStyle(Theme.textSecondary).font(.captionText)
                StatusBadge(text: p.title.isEmpty ? "Untitled" : p.title, color: Theme.textSecondary)
                if let d = p.dueAt {
                    StatusBadge(text: p.dueHasTime == false ? AppTime.date(d, weekday: true) : d.relativeDue,
                                color: Theme.textSecondary, icon: "calendar")
                }
                if let pr = p.priority { StatusBadge(text: "\(pr.label) priority", color: pr.tint, icon: "flag.fill") }
                if let proj = p.project { StatusBadge(text: proj, color: Theme.textSecondary, icon: "folder") }
                ForEach(p.tags, id: \.self) { StatusBadge(text: "#\($0)", color: Theme.textSecondary) }
                if let r = RepeatRule.label(p.repeat, every: p.repeatEvery) {
                    StatusBadge(text: r, color: Theme.textSecondary, icon: "repeat")
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text("Understood: ") + Text(understoodSummary(p)))
        }
    }

    private func understoodSummary(_ p: ParsedTask) -> String {
        var parts = [p.title.isEmpty ? "Untitled" : p.title]
        if let d = p.dueAt { parts.append(p.dueHasTime == false ? AppTime.date(d, weekday: true) : d.relativeDue) }
        if let pr = p.priority { parts.append("\(pr.label) priority") }
        if let proj = p.project { parts.append("project \(proj)") }
        parts += p.tags.map { "tag \($0)" }
        if let r = RepeatRule.label(p.repeat, every: p.repeatEvery) { parts.append(r) }
        return parts.joined(separator: ", ")
    }

    private var dateMenu: some View {
        Menu {
            Button("Today") { setDay(0) }
            Button("Tomorrow") { setDay(1) }
            Button("In a Week") { setDay(7) }
            Button("Pick a Date & Time…") { pickingDate = true }
            if due != nil { Divider(); Button("From the Text") { due = nil } }
        } label: {
            Label(due.map { dueHasTime ? $0.relativeDue : AppTime.date($0, weekday: true) } ?? "Date", systemImage: "calendar")
        }
        .fixedSize()
        .popover(isPresented: $pickingDate) {
            VStack(alignment: .leading, spacing: Space.sm) {
                DatePicker("Date", selection: Binding(get: { due ?? .now }, set: { due = $0 }),
                           displayedComponents: dueHasTime ? [.date, .hourAndMinute] : [.date])
                    .datePickerStyle(.graphical).labelsHidden()
                Toggle("Include a time", isOn: $dueHasTime)
                Button("Done") { if due == nil { due = .now }; pickingDate = false }.primaryAction()
            }
            .padding(Layout.cardPadding)
        }
    }

    private func setDay(_ d: Int) {
        let cal = AppTime.calendar
        due = cal.date(byAdding: .day, value: d, to: cal.startOfDay(for: .now))
        dueHasTime = false
    }

    private func preview() async {
        let t = text.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty, let api = store.api else { parsed = nil; return }
        try? await Task.sleep(for: .milliseconds(250))
        if Task.isCancelled { return }
        parsed = try? await api.post("/tasks/parse", ["text": t])
    }

    private func add() async {
        let t = text.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty, !saving else { return }
        saving = true
        defer { saving = false }
        // The error shows here: the page's banner is hidden behind the popover.
        error = await store.create(text: t, notes: notes, due: due, dueHasTime: dueHasTime, priority: priority,
                                   projectId: projectId)
        if error == nil { dismiss() }
    }
}
