import SwiftUI

/// Settings → Academics: study sessions, reminders, reports, priority weights, local AI models.
struct AcademicSettingsSection: View {
    @Environment(\.api) private var api
    @State private var s: AcadSettings?
    @State private var reminderText = ""
    @State private var error: String?

    var body: some View {
        Section {
            if s != nil {
                Stepper("Study sessions of \(s!.sessionMinutes) min", value: bind(\.sessionMinutes), in: 15...240, step: 5)
                Stepper("Break between sessions: \(s!.breakMinutes) min", value: bind(\.breakMinutes), in: 0...60, step: 5)
                Stepper("At most \(String(format: "%g", s!.maxStudyHoursPerDay)) h of study a day",
                        value: bind(\.maxStudyHoursPerDay), in: 0.5...14, step: 0.5)
                HStack {
                    Text("Remind me about deadlines and exams")
                    TextField("Days before deadlines and exams to remind me", text: $reminderText, prompt: Text("7, 3, 1, 0"))
                        .labelsHidden()
                        .frame(width: 110).onSubmit { saveReminderDays() }
                        .onChange(of: reminderText) {  // also saves when you click away (no Return needed)
                            let text = reminderText
                            Task {
                                try? await Task.sleep(for: .milliseconds(900))
                                if text == reminderText { saveReminderDays() }
                            }
                        }
                    Text("days before").foregroundStyle(.secondary).accessibilityHidden(true)
                }
                Toggle("Remind about overdue assignment steps", isOn: bind(\.remindMilestones))
                Toggle("Remind when flashcards are due", isOn: bind(\.remindFlashcards))
                Toggle("Weekly report on Sunday evening", isOn: bind(\.weeklyReport))
                Toggle("Monthly report on the 1st", isOn: bind(\.monthlyReport))
                DisclosureGroup("Priority weights") {
                    weight("Deadline", \.deadline)
                    weight("Share of the grade", \.weight)
                    weight("Work left vs. time left", \.effort)
                    weight("Difficulty", \.difficulty)
                    weight("Not done yet", \.progress)
                    weight("Course importance", \.course)
                }
                Picker("Lecture transcription quality", selection: bind(\.whisperModel)) {
                    Text("Fast (base)").tag("base")
                    Text("Balanced (small)").tag("small")
                    Text("Best (medium, slower, ~1.5 GB download)").tag("medium")
                }
                if let error { ErrorBanner(message: error) { self.error = nil } }
            } else if let error {
                ErrorBanner(message: error, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading academic settings…")
            }
        } header: {
            Text("Academics")
        } footer: {
            Text("Grading weights, credits and your university's grade scale: tell the assistant (e.g. “my scale is A ≥ 90…”). Everything runs on this Mac.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await load() }
    }

    private func weight(_ label: String, _ kp: WritableKeyPath<AcadWeights, Double>) -> some View {
        HStack {
            Text(label).frame(width: 190, alignment: .leading)
            Slider(value: Binding(get: { s!.weights[keyPath: kp] }, set: { v in
                var x = s!
                x.weights[keyPath: kp] = v.rounded()
                s = x
            }), in: 0...100) { editing in if !editing { Task { await save() } } }
            .accessibilityLabel(label)
            Text("\(Int(s!.weights[keyPath: kp]))").monospacedDigit().frame(width: 30)
        }
    }

    private func bind<T>(_ kp: WritableKeyPath<AcadSettings, T>) -> Binding<T> {
        Binding(get: { s![keyPath: kp] }, set: { v in s![keyPath: kp] = v; Task { await save() } })
    }

    private func load() async {
        do {
            s = try await api?.get("/academic/settings")
            reminderText = s?.reminderDays.map(String.init).joined(separator: ", ") ?? ""
            if s != nil, error?.hasPrefix("Couldn’t load") == true { error = nil }
        } catch { self.error = "Couldn’t load the academic settings. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func saveReminderDays() {
        let days = reminderText.split(whereSeparator: { ",; ".contains($0) }).compactMap { Int($0) }
        guard !days.isEmpty else { return }
        s?.reminderDays = days
        Task { await save() }
    }

    private func save() async {
        guard let s else { return }
        do { self.s = try await api?.put("/academic/settings", s); error = nil }
        catch {
            self.error = "Couldn’t save that change, so it’s been put back. Try again in a moment. (\(error.localizedDescription))"
            await load()
        }
    }
}
