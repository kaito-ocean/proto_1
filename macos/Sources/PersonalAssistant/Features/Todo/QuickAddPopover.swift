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
    @FocusState private var focus: Field?
    enum Field { case title, notes }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.md) {
            Text("New To-Do").font(.cardTitle)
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
                    .fixedSize().help("Priority")
                Picker(selection: $projectId) {
                    Text(defaultProjectName).tag(Int??.none)
                    Divider()
                    Text("Inbox").tag(Int??.some(nil))
                    ForEach(store.projects) { Text($0.name).tag(Int??.some($0.id)) }
                } label: { Image(systemName: "folder") }
                    .fixedSize().help("Project")
                Spacer(minLength: 0)
            }
            .controlSize(.small)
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
        .frame(width: 480)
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
            HStack(spacing: Space.xs) {
                Image(systemName: "sparkles").foregroundStyle(Theme.accent).font(.caption)
                StatusBadge(text: p.title.isEmpty ? "Untitled" : p.title, color: Theme.textSecondary)
                if let d = p.dueAt {
                    StatusBadge(text: p.dueHasTime == false ? AppTime.date(d, weekday: true) : d.relativeDue,
                                color: Theme.info, icon: "calendar")
                }
                if let pr = p.priority { StatusBadge(text: pr.label, color: pr.tint, icon: "flag.fill") }
                if let proj = p.project { StatusBadge(text: proj, color: Theme.accent, icon: "folder") }
                ForEach(p.tags, id: \.self) { StatusBadge(text: "#\($0)", color: Theme.textSecondary) }
                if let r = RepeatRule.label(p.repeat, every: p.repeatEvery) { StatusBadge(text: r, color: Theme.info, icon: "repeat") }
            }
            .lineLimit(1)
        }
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
        if await store.create(text: t, notes: notes, due: due, dueHasTime: dueHasTime, priority: priority,
                              projectId: projectId) {
            dismiss()
        }
    }
}
