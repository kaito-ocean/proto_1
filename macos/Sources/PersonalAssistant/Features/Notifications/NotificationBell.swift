import SwiftUI

/// Toolbar bell: shows the unread count and opens/closes the reminders side panel.
struct NotificationBell: View {
    @Environment(DataEvents.self) private var events
    @Binding var panelOpen: Bool

    var body: some View {
        let unread = events.unreadReminders
        let count = String(AttributedString(localized: "^[\(unread) unread reminder](inflect: true)").characters)
        Button { panelOpen.toggle() } label: {
            // Filled bell while something is unread (filled = active), plus the count; never colour alone.
            Image(systemName: unread > 0 ? "bell.fill" : "bell")
                .overlay(alignment: .topTrailing) {
                    if unread > 0 {
                        Text(unread > 99 ? "99+" : "\(unread)").font(.badge).monospacedDigit()
                            .foregroundStyle(Theme.onDanger)
                            .padding(.horizontal, Space.xs).background(Theme.danger, in: Capsule())
                            .fixedSize()
                            .offset(x: Space.sm, y: -Space.sm)
                    }
                }
        }
        .help(panelOpen ? "Hide reminders (⌥⌘R)" : unread > 0 ? "\(count) (⌥⌘R)" : "Reminders (⌥⌘R)")
        .accessibilityLabel(panelOpen ? "Hide reminders" : "Reminders")
        .accessibilityValue(unread > 0 ? count : "")
    }
}

/// Right-hand side panel listing reminders. Uses the window's full height, can be resized and closed.
struct ReminderPanel: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var isOpen: Bool  // macOS keeps a closed panel's toolbar items around, so they're only added while open
    var open: (SidebarItem) -> Void
    var close: () -> Void

    @AppStorage("remindersUnreadOnly") private var unreadOnly = false
    @State private var items: [AppNotification] = []
    @State private var panelWidth: CGFloat = 340
    @State private var loaded = false
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        VStack(spacing: 0) {
            if loaded, let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                    .padding(Space.md)
            }
            if !loaded {
                Group {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load reminders",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    } else {
                        LoadingState(text: "Loading reminders…")
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.top, Space.xl)
            } else if shown.isEmpty {
                EmptyState(icon: unreadOnly ? "checkmark.circle" : "bell", title: unreadOnly ? "All caught up" : "No reminders yet", message: unreadOnly
                                           ? "Nothing unread. Switch to All to see earlier reminders."
                                           : "Upcoming assignments, overdue tasks, events, habits and a daily planning nudge show up here.")
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.top, Space.xl)
            } else {
                List {
                    ForEach(groups, id: \.title) { group in
                        Section(group.title) {
                            ForEach(group.items) { n in
                                ReminderRow(n: n, onOpen: { Task { await tap(n) } }, onToggleRead: { Task { await toggleRead(n) } })
                            }
                        }
                    }
                }
                .listStyle(.inset).themedScroll()
            }
        }
        .frame(minWidth: 260, maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Theme.background)
        .topLine()
        .background {
            // Measure the panel so its toolbar bar can span the full width.
            GeometryReader { g in
                Color.clear
                    .onAppear { panelWidth = g.size.width }
                    .onChange(of: g.size.width) { _, w in panelWidth = w }
            }
        }
        .solidToolbar()
        .toolbar {
            // Shown in the strip above the panel (macOS places an inspector's toolbar items there).
            if isOpen {
                ToolbarItem {
                    // One item sized to the panel: filter on the left edge, More and Close on the right edge.
                    HStack(spacing: Space.md) {
                        Picker("Show", selection: $unreadOnly) {
                            Text("All").tag(false)
                            Text(events.unreadReminders > 0 ? "Unread (\(events.unreadReminders))" : "Unread").tag(true)
                        }
                        .pickerStyle(.segmented).labelsHidden().fixedSize()
                        .help("Show all reminders or only unread ones")
                        Spacer(minLength: 0)
                        Menu {
                            Button("Mark All as Read") { Task { await markAll() } }.disabled(events.unreadReminders == 0)
                            Button("Check for New Reminders Now") { Task { await scanNow() } }
                        } label: { Image(systemName: "ellipsis.circle") }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                        .help("More reminder actions").accessibilityLabel("More reminder actions")
                        IconButton(icon: "xmark", help: "Close reminders (⌥⌘R)", action: close)
                    }
                    .frame(width: max(panelWidth - Space.xxl, 200))
                }
            }
        }
        .task(id: "\(events.dataVersion)|\(events.unreadReminders)") { await load() }
    }

    private var shown: [AppNotification] { unreadOnly ? items.filter { !$0.read } : items }

    private var groups: [(title: String, items: [AppNotification])] {
        let cal = AppTime.calendar
        let today = shown.filter { cal.isDateInToday($0.createdAt) }
        let yesterday = shown.filter { cal.isDateInYesterday($0.createdAt) }
        let earlier = shown.filter { !cal.isDateInToday($0.createdAt) && !cal.isDateInYesterday($0.createdAt) }
        return [("Today", today), ("Yesterday", yesterday), ("Earlier", earlier)].filter { !$0.1.isEmpty }
    }

    private func load() async {
        guard let api else { return }
        do {
            items = try await api.get("/notifications", query: ["limit": "100"])
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            fail(loaded ? "Couldn’t refresh reminders. Try again in a moment." : "Check that proto_1’s backend is running, then try again.",
                 error) { Task { await load() } }
        }
    }

    /// Shows what failed and what to do next, with the system detail in brackets and a Try Again.
    private func fail(_ what: String, _ error: Error, retry: @escaping () -> Void) {
        self.error = "\(what) (\(error.localizedDescription))"
        self.retry = retry
    }

    private func tap(_ n: AppNotification) async {
        if !n.read { _ = await markRead(n) }  // still opens the page if marking fails
        await events.refreshUnread(api)
        if let link = n.link, let item = SidebarItem(rawValue: link) { open(item) }
    }

    private func toggleRead(_ n: AppNotification) async {
        // The API only marks as read; "unread" isn't needed for reminders, so this is mark-read only.
        guard !n.read else { return }
        if await markRead(n) { await events.refreshUnread(api) }
    }

    private func markRead(_ n: AppNotification) async -> Bool {
        do {
            let _: AppNotification? = try await api?.post("/notifications/\(n.id)/read", [String: String]())
            return true
        } catch {
            fail("Couldn’t mark “\(n.title)” as read. Try again in a moment.", error) { Task { await toggleRead(n) } }
            return false
        }
    }

    private func markAll() async {
        struct OK: Decodable { let ok: Bool }
        do {
            let _: OK? = try await api?.post("/notifications/read_all", [String: String]())
            await events.refreshUnread(api)
        } catch {
            fail("Couldn’t mark all reminders as read. Try again in a moment.", error) { Task { await markAll() } }
        }
    }

    private func scanNow() async {
        struct Created: Decodable { let created: Int }
        do {
            let _: Created? = try await api?.post("/notifications/scan", [String: String]())
            await events.refreshUnread(api)
        } catch {
            fail("Couldn’t check for new reminders. Try again in a moment.", error) { Task { await scanNow() } }
        }
    }
}

private struct ReminderRow: View {
    let n: AppNotification
    var onOpen: () -> Void
    var onToggleRead: () -> Void
    @State private var hovering = false

    var body: some View {
        HStack(alignment: .top, spacing: Space.md) {
            Image(systemName: icon).font(.system(size: IconSize.large))
                .foregroundStyle(n.read ? Theme.textMuted : color)
                .frame(width: IconSize.button)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(n.title)
                    .font(.bodyText)
                    .fontWeight(n.read ? .regular : .semibold)
                    .foregroundStyle(n.read ? Theme.textSecondary : Theme.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
                if let b = n.body, !b.isEmpty {
                    Text(b).font(.secondaryText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
                }
                Text(n.link != nil ? "\(AppTime.time(n.createdAt)) · Click to open" : AppTime.time(n.createdAt))
                    .font(.captionText).foregroundStyle(Theme.textMuted)
            }
            Spacer(minLength: 0)
            if !n.read {
                Button(action: onToggleRead) {
                    Image(systemName: hovering ? "checkmark.circle" : "circle.fill")
                        .font(hovering ? .bodyText : .smallText)
                        .foregroundStyle(Theme.accent)
                        .frame(width: IconSize.button, height: IconSize.button)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press).help("Mark as read").accessibilityLabel("Mark “\(n.title)” as read")
            }
        }
        .padding(.vertical, Space.xs)
        .pressable(spoken, action: onOpen)
        .accessibilityAction(named: "Mark as Read") { if !n.read { onToggleRead() } }
        .onHover { hovering = $0 }
        .contextMenu {
            if n.link != nil { Button("Open", action: onOpen) }
            if !n.read { Button("Mark as Read", action: onToggleRead) }
        }
    }

    /// The row as one VoiceOver element: unread first (it's otherwise only shown by weight and a dot).
    private var spoken: String {
        [n.read ? nil : "Unread", n.title, n.body.flatMap { $0.isEmpty ? nil : $0 }, AppTime.time(n.createdAt)]
            .compactMap { $0 }.joined(separator: ", ")
    }

    private var icon: String {
        switch n.kind {
        case "assignment_due": "graduationcap.fill"
        case "task_overdue": "exclamationmark.circle.fill"
        case "task_reminder": "bell.fill"
        case "event_soon": "calendar"
        case "habit": "flame.fill"
        case "daily_plan": "sparkles"
        default: "bell.fill"
        }
    }

    private var color: Color {
        // Red only for overdue (a meaning); every other kind is told apart by its icon, in the accent.
        n.kind == "task_overdue" ? Theme.danger : Theme.accent
    }
}

/// Settings → Reminders
struct NotificationSettingsSection: View {
    @Environment(\.api) private var api
    @State private var s: NotificationSettings?
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        Section("Reminders") {
            if let b = Binding($s) {
                Toggle("Assignments and exams due soon", isOn: b.assignments)
                if b.wrappedValue.assignments {
                    Stepper("Remind ^[\(b.wrappedValue.assignmentHoursBefore) hour](inflect: true) before", value: b.assignmentHoursBefore, in: 1...168)
                }
                Toggle("Overdue tasks", isOn: b.overdueTasks)
                Toggle("Upcoming events and classes", isOn: b.events)
                if b.wrappedValue.events {
                    Stepper("Remind ^[\(b.wrappedValue.eventMinutesBefore) minute](inflect: true) before", value: b.eventMinutesBefore, in: 1...240, step: 5)
                }
                Toggle("Habits not done yet", isOn: b.habits)
                if b.wrappedValue.habits { timeRow("Habit reminder at", b.habitReminderTime) }
                Toggle("Daily planning reminder", isOn: b.dailyPlan)
                if b.wrappedValue.dailyPlan { timeRow("Planning reminder at", b.dailyPlanTime) }
                Text("Reminders appear under the bell in the toolbar. Mac notifications, Telegram delivery and quiet hours are in Settings → Daily Assistant.")
                    .font(.captionText).foregroundStyle(Theme.textSecondary)
            } else if error == nil {
                LoadingState(text: "Loading reminder settings…")
            }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry) }
        }
        .task { await load() }
        .onChange(of: s) { old, new in
            guard old != nil, let new else { return }
            Task { await save(new) }
        }
    }

    private func load() async {
        guard let api else { return }
        do {
            s = try await api.get("/notifications/settings")
            error = nil; retry = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t load reminder settings. Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
    }

    private func save(_ new: NotificationSettings) async {
        guard let api else { return }
        do {
            let _: NotificationSettings = try await api.patch("/notifications/settings", new)
            error = nil; retry = nil
        } catch {
            self.error = "Couldn’t save reminder settings. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await save(new) } }
        }
    }

    private func timeRow(_ label: String, _ value: Binding<String>) -> some View {
        DatePicker(label, selection: Binding(
            get: {
                let p = value.wrappedValue.split(separator: ":").compactMap { Int($0) }
                return AppTime.calendar.date(bySettingHour: p.first ?? 8, minute: p.last ?? 0, second: 0, of: .now)!
            },
            set: {
                let c = AppTime.calendar.dateComponents([.hour, .minute], from: $0)
                value.wrappedValue = String(format: "%02d:%02d", c.hour!, c.minute!)
            }), displayedComponents: .hourAndMinute)
    }
}
