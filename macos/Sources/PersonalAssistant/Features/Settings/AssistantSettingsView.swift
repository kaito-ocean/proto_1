import SwiftUI

/// Settings → Daily Assistant: what the background assistant does and when.
struct AssistantSettingsSection: View {
    @Environment(\.api) private var api
    @State private var state: AssistantState?
    @State private var error: String?
    @State private var info: String?
    @State private var working: String?
    @State private var openAtLogin = BackgroundPrefs.openAtLogin
    @State private var keepRunning = BackgroundPrefs.keepRunning

    var body: some View {
        Section {
            if let s = state?.settings {
                Toggle("Assistant works in the background", isOn: bind(\.enabled))
                    .help("Briefings, suggestions and check-ins while proto_1 is open (also from the menu bar).")
                if let error { ErrorBanner(message: error) { self.error = nil } }
                if s.enabled { content(s) }
            } else if let error {
                ErrorBanner(message: error, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading assistant settings…")
            }
        } header: {
            Text("Daily Assistant")
        } footer: {
            Text("Suggestions never change anything by themselves: you get Add / Skip buttons. Everything runs on this Mac; Telegram messages go through Telegram.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await load() }
    }

    @ViewBuilder private func content(_ s: AssistantSettings) -> some View {
        // Briefings
        HStack {
            Text("Morning briefing")
            Spacer()
            HHMMPicker(label: "Morning briefing time", value: bind(\.morningTime)).labelsHidden().disabled(!s.morningOn)
            Toggle("Morning briefing", isOn: bind(\.morningOn)).labelsHidden().toggleStyle(.switch)
        }
        HStack {
            Text("Evening review")
            Spacer()
            HHMMPicker(label: "Evening review time", value: bind(\.eveningTime)).labelsHidden().disabled(!s.eveningOn)
            Toggle("Evening review", isOn: bind(\.eveningOn)).labelsHidden().toggleStyle(.switch)
        }

        // Check-ins
        Toggle("Check-ins during the day", isOn: bind(\.checkinOn))
        if s.checkinOn {
            Picker("How often", selection: bind(\.checkinHours)) {
                if !Self.frequencies.contains(where: { $0.0 == s.checkinHours }) {
                    Text("Every \(hoursText(s.checkinHours))").tag(s.checkinHours)
                }
                ForEach(Self.frequencies, id: \.0) { Text($0.1).tag($0.0) }
            }
            .padding(.leading, Space.xl)
            HStack {
                Text("Between").accessibilityHidden(true)
                HHMMPicker(label: "Check-ins from", value: bind(\.checkinStart)).labelsHidden()
                Text("and").accessibilityHidden(true)
                HHMMPicker(label: "Check-ins until", value: bind(\.checkinEnd)).labelsHidden()
            }
            .padding(.leading, Space.xl)
            let times = checkinTimes(s)
            VStack(alignment: .leading, spacing: Space.xxs) {
                if times.isEmpty {
                    Label("No check-ins fit between those times — widen the window or check in more often.",
                          systemImage: "exclamationmark.triangle").foregroundStyle(Theme.warning)
                } else {
                    Text("\(times.count) a day, at " + times.joined(separator: ", ")).foregroundStyle(.secondary)
                }
                if times.count > s.maxPerDay {
                    Label("Your daily limit (\(s.maxPerDay) suggestions and check-ins) will skip some of these. Raise the daily limit below.",
                          systemImage: "exclamationmark.triangle")
                        .foregroundStyle(Theme.warning)
                }
            }
            .font(.captionText)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.leading, Space.xl)
        }

        // Suggestions
        Toggle("Suggest study time when a deadline is close and nothing is planned", isOn: bind(\.nudgeStudy))
        if s.nudgeStudy {
            Stepper("Look \(s.deadlineHours) hours ahead", value: bind(\.deadlineHours), in: 6...168, step: 6)
                .padding(.leading, Space.xl)
        }
        Toggle("Tell me about Canvas changes (new work, moved deadlines, grades)", isOn: bind(\.nudgeCanvas))
        Toggle("Warn me about schedule clashes today and tomorrow", isOn: bind(\.nudgeConflict))
        ForEach(Array((state?.status.paused ?? [:]).keys).sorted(), id: \.self) { kind in
            HStack {
                Label("\(kind.capitalized) suggestions paused until \(state?.status.paused[kind] ?? "")",
                      systemImage: "pause.circle").foregroundStyle(Theme.warning)
                Spacer()
                Button("Resume") { Task { await resume(kind) } }
            }
        }
        Stepper("At most \(s.maxPerDay) suggestions and check-ins a day", value: bind(\.maxPerDay), in: 1...50)
        LabeledContent("Quiet hours") {
            HStack {
                HHMMPicker(label: "Quiet hours start", value: bind(\.quietStart)).labelsHidden()
                Text("to").accessibilityHidden(true)
                HHMMPicker(label: "Quiet hours end", value: bind(\.quietEnd)).labelsHidden()
            }
        }
        Text("No suggestions or check-ins (and no Telegram or Mac notifications for reminders) during quiet hours. Briefings still come at their times.")
            .font(.captionText).foregroundStyle(.secondary)

        // Delivery
        Toggle("Send to Telegram (needs the bot connected and you set as owner)", isOn: bind(\.telegram))
        Toggle("Add pictures (briefings, weekly report, Agent reports, replies with cards or charts)",
               isOn: bind(\.telegramPictures))
            .disabled(state?.settings.telegram != true)
            .padding(.leading, Space.lg)
            .help("Drawn by this app, the same way the cards look here. Needs proto_1 to be running.")
        Toggle("Show Mac notifications", isOn: bind(\.desktop))
            .help(DesktopNotifier.available ? "macOS asks once whether proto_1 may show notifications."
                                            : "Available in the installed app.")
        Toggle("Keep running in the menu bar when the window is closed", isOn: Binding(
            get: { keepRunning }, set: { keepRunning = $0; BackgroundPrefs.keepRunning = $0 }))
        Toggle("Open proto_1 when I log in", isOn: Binding(get: { openAtLogin }, set: { setLogin($0) }))

        // Status and try-it buttons
        if let st = state?.status {
            LabeledContent("Next") {
                Text([st.nextMorning.map { "briefing \($0)" }, st.nextEvening.map { "review \($0)" },
                      st.nextCheckin.map { "check-in \($0)" }].compactMap { $0 }.joined(separator: " · "))
                    .foregroundStyle(.secondary)
            }
        }
        // Side by side when there's room; stacked in a narrow window so no button is cut off.
        ViewThatFits(in: .horizontal) {
            HStack { tryButtons }
            VStack(alignment: .leading) { tryButtons }
        }
        .disabled(working != nil)
        if let info { Text(info).font(.captionText).foregroundStyle(.secondary).textSelection(.enabled) }
    }

    @ViewBuilder private var tryButtons: some View {
        Button(working == "morning" ? "Writing…" : "Send Morning Briefing Now") { Task { await run("morning") } }
        Button(working == "evening" ? "Writing…" : "Send Evening Review Now") { Task { await run("evening") } }
        Button(working == "checkin" ? "Thinking…" : "Check In Now") { Task { await run("checkin") } }
    }

    static let frequencies: [(Double, String)] = [
        (0.5, "Every 30 minutes"), (1, "Every hour"), (1.5, "Every 1½ hours"), (2, "Every 2 hours"),
        (3, "Every 3 hours"), (4, "Every 4 hours"), (6, "Every 6 hours"), (8, "Every 8 hours"),
    ]

    /// When check-ins happen in a day (same rule as the backend: every N hours after the start, up to the end).
    private func checkinTimes(_ s: AssistantSettings) -> [String] {
        func minutes(_ t: String) -> Int? {
            let p = t.split(separator: ":").compactMap { Int($0) }
            return p.count == 2 ? p[0] * 60 + p[1] : nil
        }
        guard let a = minutes(s.checkinStart), let b = minutes(s.checkinEnd), s.checkinHours > 0 else { return [] }
        let step = Int(s.checkinHours * 60)
        var out: [String] = []
        var t = a + step
        while t <= b && out.count < 48 {
            let d = AppTime.calendar.date(bySettingHour: t / 60, minute: t % 60, second: 0, of: .now) ?? .now
            out.append(AppTime.time(d))
            t += step
        }
        return out
    }

    private func hoursText(_ h: Double) -> String {
        h == 1 ? "hour" : (h == h.rounded() ? "\(Int(h)) hours" : String(format: "%.1f hours", h))
    }

    /// A binding to one setting that saves immediately.
    private func bind<T>(_ kp: WritableKeyPath<AssistantSettings, T>) -> Binding<T> {
        Binding(get: { state!.settings[keyPath: kp] }, set: { value in
            guard var s = state?.settings else { return }
            s[keyPath: kp] = value
            state?.settings = s
            Task { await save(s) }
        })
    }

    private func load() async {
        do {
            state = try await api?.get("/assistant/settings")
            if error?.hasPrefix("Couldn’t load") == true { error = nil }
        } catch {
            if state == nil { self.error = "Couldn’t load the assistant settings. Try again in a moment. (\(error.localizedDescription))" }
        }
    }

    private func save(_ s: AssistantSettings) async {
        do {
            state = try await api?.put("/assistant/settings", s)
            error = nil
        } catch {
            self.error = "Couldn’t save that change, so it’s been put back. Try again in a moment. (\(error.localizedDescription))"
            await load()
        }
    }

    private func resume(_ kind: String) async {
        do { state = try await api?.post("/assistant/resume/\(kind)", [String: String]()) }
        catch { self.error = "Couldn’t resume \(kind) suggestions. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func run(_ what: String) async {
        working = what
        defer { working = nil }
        do {
            let m: AssistantMessage = try await api!.post("/assistant/run/\(what)", [String: String]())
            info = [m.title, m.body].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "\n")
            await load()
        } catch {
            self.error = "Couldn’t run it now. Check that the AI is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func setLogin(_ on: Bool) {
        do {
            try BackgroundPrefs.setOpenAtLogin(on)
        } catch {
            self.error = "Couldn’t change Open at Login. Add or remove proto_1 in System Settings → General → Login Items instead. (\(error.localizedDescription))"
        }
        openAtLogin = BackgroundPrefs.openAtLogin
    }
}
