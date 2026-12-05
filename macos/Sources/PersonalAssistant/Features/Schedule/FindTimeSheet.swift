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
                Stepper("Duration: \(durationText)", value: $minutes, in: 15...480, step: 15)
                Picker("Kind", selection: $activity) {
                    Text("Anything (working hours)").tag("any")
                    Text("Study (study hours)").tag("study")
                    Text("Gym (gym hours)").tag("gym")
                }
                Picker("When", selection: $range) { ForEach(Range.allCases) { Text($0.rawValue).tag($0) } }
            }
            Section {
                if loading { ProgressView() }
                if let r = result {
                    if r.slots.isEmpty { Text(r.note ?? "No free time found.").foregroundStyle(.secondary) }
                    ForEach(r.slots) { s in
                        HStack {
                            VStack(alignment: .leading, spacing: Space.xxs) {
                                Text("\(AppTime.date(s.start, weekday: true)), \(AppTime.time(s.start))–\(AppTime.time(s.end))")
                                Text(s.reasons.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("Add…") { onPick(s, title, minutes); dismiss() }
                        }
                    }
                    if let note = r.note, !r.slots.isEmpty { Text(note).font(.caption).foregroundStyle(.secondary) }
                    if r.source == "cached" {
                        Text("Google is unreachable: using the last synced events.").font(.caption).foregroundStyle(Theme.warning)
                    }
                }
            } header: {
                Text("Suggestions")
            } footer: {
                Text("Only time inside your preferred hours counts, with a buffer around other events. Change these in Settings → Scheduling.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 500, height: 520)
        .sheetTitle("Find Time")
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        .task(id: "\(minutes)|\(activity)|\(range)") { await search() }
    }

    private var durationText: String {
        minutes >= 60 ? String(format: "%g h", Double(minutes) / 60) : "\(minutes) min"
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
            result = try await api.get("/calendar/availability", query: [
                "start_date": DayString.from(today), "end_date": DayString.from(end), "duration": String(minutes),
                "activity": activity, "count": "5"])
            error = nil
        } catch is CancellationError {
        } catch { self.error = error.localizedDescription }
    }
}
