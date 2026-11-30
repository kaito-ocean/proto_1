import SwiftUI

struct TimeWindow: Codable, Hashable, Sendable {
    var start: String
    var end: String
}

struct BlockedTime: Codable, Hashable, Sendable {
    var start: String
    var end: String
    var days: [Int]
    var label: String
}

struct SchedulingPreferences: Codable, Equatable, Sendable {
    var defaultCalendarId: String?
    var workingHours: TimeWindow
    var studyHours: [TimeWindow]
    var gymHours: [TimeWindow]
    var blocked: [BlockedTime]
    var daysAvailable: [Int]
    var defaultDurationMin: Int
    var bufferMin: Int
    var minFreeMin: Int
    var confirmBeforeCreating: Bool

    // Explicit, so choosing "Primary" (nil) clears the saved default instead of being left out.
    enum CodingKeys: String, CodingKey {
        case defaultCalendarId, workingHours, studyHours, gymHours, blocked, daysAvailable, defaultDurationMin,
             bufferMin, minFreeMin, confirmBeforeCreating
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(defaultCalendarId, forKey: .defaultCalendarId)
        try c.encode(workingHours, forKey: .workingHours)
        try c.encode(studyHours, forKey: .studyHours)
        try c.encode(gymHours, forKey: .gymHours)
        try c.encode(blocked, forKey: .blocked)
        try c.encode(daysAvailable, forKey: .daysAvailable)
        try c.encode(defaultDurationMin, forKey: .defaultDurationMin)
        try c.encode(bufferMin, forKey: .bufferMin)
        try c.encode(minFreeMin, forKey: .minFreeMin)
        try c.encode(confirmBeforeCreating, forKey: .confirmBeforeCreating)
    }
}

/// A time picker bound to an "HH:MM" string ("24:00" shown as midnight).
struct HHMMPicker: View {
    let label: String
    @Binding var value: String

    var body: some View {
        DatePicker(label, selection: Binding(
            get: {
                let p = value.split(separator: ":").compactMap { Int($0) }
                return AppTime.calendar.date(bySettingHour: min(p.first ?? 9, 23), minute: p.last ?? 0, second: 0, of: .now)!
            },
            set: {
                let c = AppTime.calendar.dateComponents([.hour, .minute], from: $0)
                value = String(format: "%02d:%02d", c.hour!, c.minute!)
            }), displayedComponents: .hourAndMinute)
    }
}

/// Settings → Scheduling: how sudoAI looks for free time (also used by the assistant).
struct SchedulingSettingsSection: View {
    @Environment(\.api) private var api
    @State private var prefs: SchedulingPreferences?
    @State private var saved: SchedulingPreferences?
    @State private var calendars: [GoogleCalendarItem] = []
    @State private var error: String?

    private static let dayNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    var body: some View {
        Section {
            if let b = Binding($prefs) {
                if !calendars.isEmpty {
                    Picker("Default calendar", selection: b.defaultCalendarId) {
                        Text("Primary").tag(String?.none)
                        ForEach(calendars.filter(\.writable)) { Text($0.summary).tag(String?.some($0.id)) }
                    }
                }
                HStack {
                    HHMMPicker(label: "Working hours", value: b.workingHours.start)
                    Text("–")
                    HHMMPicker(label: "", value: b.workingHours.end).labelsHidden()
                }
                windowList("Study hours", b.studyHours)
                windowList("Gym hours", b.gymHours)
                LabeledContent("Days available") {
                    HStack(spacing: Space.xs) {
                        ForEach(0..<7, id: \.self) { i in
                            Toggle(Self.dayNames[i], isOn: Binding(
                                get: { b.wrappedValue.daysAvailable.contains(i) },
                                set: { on in
                                    var d = Set(b.wrappedValue.daysAvailable)
                                    if on { d.insert(i) } else { d.remove(i) }
                                    b.wrappedValue.daysAvailable = d.sorted()
                                }))
                            .toggleStyle(.button)
                        }
                    }
                }
                Stepper("Default event length: \(b.wrappedValue.defaultDurationMin) min", value: b.defaultDurationMin, in: 5...720, step: 5)
                Stepper("Buffer between activities: \(b.wrappedValue.bufferMin) min", value: b.bufferMin, in: 0...60, step: 5)
                Stepper("Shortest useful free block: \(b.wrappedValue.minFreeMin) min", value: b.minFreeMin, in: 10...240, step: 5)
                Toggle("Ask before the assistant creates events", isOn: b.confirmBeforeCreating)
            } else {
                ProgressView()
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        } header: {
            Text("Scheduling")
        } footer: {
            Text("Free time only counts inside these hours, on these days, with a buffer around other events. Changes, moves and deletions are always confirmed.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .task { await load() }
        .task(id: prefs) { await save() }
        if let b = Binding($prefs) {
            Section {
                ForEach(b.blocked.indices, id: \.self) { i in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            TextField("Label", text: b.blocked[i].label, prompt: Text("e.g. Commute, Family time"))
                                .labelsHidden().textFieldStyle(.roundedBorder)
                            HHMMPicker(label: "", value: b.blocked[i].start).labelsHidden()
                            Text("–")
                            HHMMPicker(label: "", value: b.blocked[i].end).labelsHidden()
                            Button(role: .destructive) { b.wrappedValue.blocked.remove(at: i) } label: { Image(systemName: "minus.circle") }
                                .buttonStyle(.borderless)
                        }
                        HStack(spacing: Space.xs) {
                            ForEach(0..<7, id: \.self) { d in
                                Toggle(Self.dayNames[d], isOn: Binding(
                                    get: { b.wrappedValue.blocked[i].days.contains(d) },
                                    set: { on in
                                        var s = Set(b.wrappedValue.blocked[i].days)
                                        if on { s.insert(d) } else if s.count > 1 { s.remove(d) }
                                        b.wrappedValue.blocked[i].days = s.sorted()
                                    }))
                                .toggleStyle(.button).controlSize(.small)
                            }
                        }
                    }
                }
                Button("Add Blocked Time") {
                    b.wrappedValue.blocked.append(BlockedTime(start: "18:00", end: "19:00", days: [0, 1, 2, 3, 4], label: "Blocked"))
                }
            } header: {
                Text("Blocked times")
            } footer: {
                Text("Personal commitments that aren't in your calendar. The assistant never suggests these times.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func windowList(_ title: String, _ list: Binding<[TimeWindow]>) -> some View {
        LabeledContent(title) {
            VStack(alignment: .trailing, spacing: Space.xs) {
                ForEach(list.wrappedValue.indices, id: \.self) { i in
                    HStack {
                        HHMMPicker(label: "", value: list[i].start).labelsHidden()
                        Text("–")
                        HHMMPicker(label: "", value: list[i].end).labelsHidden()
                        Button { list.wrappedValue.remove(at: i) } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.borderless).disabled(list.wrappedValue.count <= 1)
                    }
                }
                Button("Add Range") { list.wrappedValue.append(TimeWindow(start: "19:00", end: "21:00")) }
                    .buttonStyle(.link).font(.caption)
            }
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            let p: SchedulingPreferences = try await api.get("/settings/scheduling")
            prefs = p
            saved = p
            let st: CalendarStatus? = try? await api.get("/calendar/status")
            if st?.connected == true { calendars = (try? await api.get("/calendar/calendars")) ?? [] }
        } catch { self.error = error.localizedDescription }
    }

    private func save() async {
        guard let api, let p = prefs, let s = saved, p != s else { return }
        try? await Task.sleep(for: .milliseconds(600))
        if Task.isCancelled { return }
        do {
            saved = try await api.patch("/settings/scheduling", p)
            error = nil
        } catch {
            self.error = error.localizedDescription  // e.g. a range that ends before it starts
        }
    }
}
