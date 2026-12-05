import SwiftUI

struct AvailabilitySlot: Codable, Hashable, Sendable, Identifiable {
    var date: String
    var weekday: String
    var start: Date
    var end: Date
    var label: String
    var reasons: [String]
    var id: String { label + date }
}

struct AvailabilityResult: Codable, Sendable {
    var slots: [AvailabilitySlot]
    var note: String?
    var source: String
    var bufferMin: Int?
}

/// Calendar → Find time: ranked free windows from your calendars and scheduling preferences.
struct FindTimeSheet: View {
    enum Range: String, CaseIterable, Identifiable {
        case week = "This week", next7 = "Next 7 days", next14 = "Next 14 days"
        var id: String { rawValue }
    }

    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    var onPick: (AvailabilitySlot, String, Int) -> Void

    @State private var minutes = 60
    @State private var activity = "any"
    @State private var range: Range = .next7
    @State private var title = ""
    @State private var result: AvailabilityResult?
    @State private var loading = false
    @State private var error: String?

    var body: some View {
        Form {
            Section {
                TextField("What for", text: $title, prompt: Text("e.g. Study finance, Gym"))
                Stepper("Duration: \(DurationText.text(seconds: minutes * 60))", value: $minutes, in: 15...480, step: 15)
                Picker("Kind", selection: $activity) {
                    Text("Anything (working hours)").tag("any")
                    Text("Study (study hours)").tag("study")
                    Text("Gym (gym hours)").tag("gym")
                }
                Picker("When", selection: $range) { ForEach(Range.allCases) { Text($0.rawValue).tag($0) } }
            }
            Section {
                if let r = result {
                    if r.slots.isEmpty {
                        Text(r.note ?? "No free time found. Try a shorter duration or a longer range.").foregroundStyle(.secondary)
                    }
                    ForEach(r.slots) { s in
                        let when = "\(AppTime.date(s.start, weekday: true)), \(AppTime.time(s.start))–\(AppTime.time(s.end))"
                        HStack {
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Text(when)
                                Text(s.reasons.joined(separator: " · ")).font(.captionText).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Add…") { onPick(s, title, minutes); dismiss() }
                                .accessibilityLabel("Add event, \(when)")
                        }
                    }
                    if let note = r.note, !r.slots.isEmpty { Text(note).font(.captionText).foregroundStyle(.secondary) }
                    if r.source == "cached" {
                        Label("Couldn’t reach Google, so these use your last synced events.", systemImage: "exclamationmark.triangle")
                            .font(.captionText).foregroundStyle(Theme.warning)
                    }
                } else if error == nil {
                    LoadingState(text: "Finding free time…")
                }
            } header: {
                HStack(spacing: Space.sm) {
                    Text("Suggestions")
                    if loading && result != nil { ProgressView().controlSize(.small).accessibilityLabel("Updating suggestions") }
                }
            } footer: {
                Text("Only time inside your preferred hours counts, with a buffer around other events. Change these in Settings › Scheduling.")
                    .font(.captionText).foregroundStyle(.secondary)
            }
            if let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil }, onRetry: { Task { await search() } })
            }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form, height: 520)
        .sheetTitle("Find Time")
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        .task(id: "\(minutes)|\(activity)|\(range)") { await search() }
    }

    private func search() async {
        guard let api else { return }
        try? await Task.sleep(for: .milliseconds(250))
        if Task.isCancelled { return }
        let cal = AppTime.calendar
        let today = cal.startOfDay(for: .now)
        let end: Date
        switch range {
        case .week: end = cal.date(byAdding: .day, value: -1, to: cal.dateInterval(of: .weekOfYear, for: today)!.end)!
        case .next7: end = cal.date(byAdding: .day, value: 6, to: today)!
        case .next14: end = cal.date(byAdding: .day, value: 13, to: today)!
        }
        loading = true
        defer { loading = false }
        do {
            let r: AvailabilityResult = try await api.get("/calendar/availability", query: [
                "start_date": DayString.from(today), "end_date": DayString.from(end), "duration": String(minutes),
                "activity": activity, "count": "5"])
            result = r
            error = nil
            // The list changes after each choice above; say so for VoiceOver.
            let found = String(AttributedString(localized: "^[\(r.slots.count) suggestion](inflect: true)").characters)
            AccessibilityNotification.Announcement(r.slots.isEmpty ? "No free time found" : found).post()
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t find free time. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}
