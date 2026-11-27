import SwiftUI

struct GoalsView: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var goals: [Goal] = []
    @State private var editing: Goal?
    @State private var creating = false
    @State private var error: String?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) { self.error = nil } }
            Section("In progress") {
                ForEach(goals.filter { !$0.completed }) { GoalRow(goal: $0, onEdit: { editing = $0 }) }
            }
            if goals.contains(where: \.completed) {
                Section("Completed") {
                    ForEach(goals.filter(\.completed)) { GoalRow(goal: $0, onEdit: { editing = $0 }) }
                }
            }
        }
        .listStyle(.inset).themedScroll()
        .safeAreaInset(edge: .top, spacing: 0) {
            HStack {
                Spacer()
                Button { creating = true } label: { Label("New goal", systemImage: "plus") }
            }
            .padding(.horizontal).padding(.vertical, 10)
        }
        .overlay {
            if goals.isEmpty {
                ContentUnavailableView {
                    Label("No goals yet", systemImage: "target")
                } description: {
                    Text("Write down longer-term goals and track progress toward them.")
                } actions: { Button("Add Goal") { creating = true } }
            }
        }
        .navigationTitle("Goals")
        .task(id: events.dataVersion) {
            do { goals = try await api?.get("/goals") ?? [] } catch is CancellationError {} catch { self.error = error.localizedDescription }
        }
        .sheet(isPresented: $creating) { GoalEditor(goal: nil) { events.dataChanged() } }
        .sheet(item: $editing) { GoalEditor(goal: $0) { events.dataChanged() } }
    }
}

private struct GoalRow: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    let goal: Goal
    var onEdit: (Goal) -> Void
    @State private var progress: Double = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(goal.title).font(.headline).strikethrough(goal.completed)
                Spacer()
                if let d = goal.targetDate.flatMap(DayString.date) {
                    Text("by \(AppTime.date(d, year: true))").font(.caption)
                        .foregroundStyle(!goal.completed && d < .now ? .orange : .secondary)
                }
                Button("Edit") { onEdit(goal) }.buttonStyle(.borderless)
            }
            if let d = goal.description, !d.isEmpty { Text(d).font(.callout).foregroundStyle(.secondary) }
            HStack {
                Slider(value: $progress, in: 0...1, step: 0.05) { editing in
                    if !editing { Task { await save() } }
                }
                .disabled(goal.completed)
                Text("\(Int(progress * 100))%").monospacedDigit().frame(width: 40)
            }
        }
        .padding(.vertical, 4)
        .onAppear { progress = goal.progress }
        .onChange(of: goal.progress) { progress = goal.progress }
    }

    private func save() async {
        let _: Goal? = try? await api?.patch("/goals/\(goal.id)", ["progress": progress])
        events.dataChanged()
    }
}

struct GoalEditor: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let goal: Goal?
    var onSaved: () -> Void

    @State private var input = GoalInput(title: "")
    @State private var hasDate = false
    @State private var date = AppTime.calendar.date(byAdding: .month, value: 3, to: .now)!
    @State private var error: String?

    var body: some View {
        Form {
            TextField("Goal", text: $input.title, prompt: Text("e.g. Finish CFA Level 1"))
            TextField("Notes", text: Binding($input.description, default: ""), prompt: Text("Why it matters, how you'll get there"), axis: .vertical)
                .lineLimit(2...6)
            Toggle("Target date", isOn: $hasDate)
            if hasDate { DatePicker("By", selection: $date, displayedComponents: .date) }
            LabeledContent("Progress") {
                Slider(value: $input.progress, in: 0...1, step: 0.05)
                Text("\(Int(input.progress * 100))%").monospacedDigit()
            }
            if goal != nil { Toggle("Completed", isOn: $input.completed) }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 460)
        .sheetTitle(goal == nil ? "New Goal" : "Edit Goal")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            if let goal {
                ToolbarItem(placement: .destructiveAction) {
                    Button("Delete", role: .destructive) {
                        Task { try? await api?.delete("/goals/\(goal.id)"); onSaved(); dismiss() }
                    }
                }
            }
            ToolbarItem(placement: .confirmationAction) {
                Button(goal == nil ? "Add" : "Save") { Task { await save() } }
                    .disabled(input.title.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .onAppear {
            guard let g = goal else { return }
            input = GoalInput(title: g.title, description: g.description, targetDate: g.targetDate, progress: g.progress,
                              completed: g.completed)
            if let d = g.targetDate.flatMap(DayString.date) { hasDate = true; date = d }
        }
    }

    private func save() async {
        guard let api else { return }
        var body = input
        body.targetDate = hasDate ? DayString.from(date) : nil
        if body.description?.isEmpty == true { body.description = nil }
        do {
            if let goal {
                let _: Goal = try await api.patch("/goals/\(goal.id)", body)
            } else {
                let _: Goal = try await api.post("/goals", body)
            }
            onSaved(); dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
