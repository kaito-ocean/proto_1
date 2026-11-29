import SwiftUI

/// Toolbar bell: shows the unread count and opens/closes the reminders side panel.
struct NotificationBell: View {
    @Environment(DataEvents.self) private var events
    @Binding var panelOpen: Bool

    var body: some View {
        let unread = events.unreadReminders
        Button { panelOpen.toggle() } label: {
            Image(systemName: unread > 0 ? "bell.badge.fill" : "bell")
                .symbolRenderingMode(unread > 0 ? .palette : .monochrome)
                .foregroundStyle(unread > 0 ? Color.red : Color.primary, Color.primary)
                .overlay(alignment: .topTrailing) {
                    if unread > 0 {
                        Text("\(min(unread, 99))").font(.system(size: 9, weight: .bold)).foregroundStyle(.white)
                            .padding(.horizontal, 3).background(.red, in: Capsule()).offset(x: 8, y: -6)
                    }
                }
        }
        .keyboardShortcut("r", modifiers: [.command, .option])
        .help(panelOpen ? "Hide reminders (⌥⌘R)" : unread > 0 ? "\(unread) unread reminders (⌥⌘R)" : "Reminders (⌥⌘R)")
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

    var body: some View {
        VStack(spacing: 0) {
            if !loaded {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if shown.isEmpty {
                ContentUnavailableView(unreadOnly ? "All caught up" : "No reminders yet",
                                       systemImage: unreadOnly ? "checkmark.circle" : "bell",
                                       description: Text(unreadOnly
                                           ? "Nothing unread. Switch to All to see earlier reminders."
                                           : "Upcoming assignments, overdue tasks, events, habits and a daily planning nudge show up here."))
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.top, 24)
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
                    HStack(spacing: 10) {
                        Picker("Show", selection: $unreadOnly) {
                            Text("All").tag(false)
                            Text(events.unreadReminders > 0 ? "Unread (\(events.unreadReminders))" : "Unread").tag(true)
                        }
                        .pickerStyle(.segmented).labelsHidden().fixedSize()
                        .help("Show all reminders or only unread ones")
                        Spacer(minLength: 0)
                        Menu {
                            Button("Mark all as read") { Task { await markAll() } }.disabled(events.unreadReminders == 0)
                            Button("Check for new reminders now") { Task { await scanNow() } }
                        } label: { Image(systemName: "ellipsis.circle") }
                        .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                        .help("More")
                        Button(action: close) { Image(systemName: "xmark") }
                            .buttonStyle(.borderless)
                            .help("Close (⌥⌘R)")
                    }
                    .frame(width: max(panelWidth - 32, 200))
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
        items = (try? await api?.get("/notifications", query: ["limit": "100"])) ?? items
        loaded = true
    }

    private func tap(_ n: AppNotification) async {
        if !n.read { let _: AppNotification? = try? await api?.post("/notifications/\(n.id)/read", [String: String]()) }
        await events.refreshUnread(api)
        if let link = n.link, let item = SidebarItem(rawValue: link) { open(item) }
    }

    private func toggleRead(_ n: AppNotification) async {
        // The API only marks as read; "unread" isn't needed for reminders, so this is mark-read only.
        guard !n.read else { return }
        let _: AppNotification? = try? await api?.post("/notifications/\(n.id)/read", [String: String]())
        await events.refreshUnread(api)
    }

    private func markAll() async {
        struct OK: Decodable { let ok: Bool }
        let _: OK? = try? await api?.post("/notifications/read_all", [String: String]())
        await events.refreshUnread(api)
    }

    private func scanNow() async {
        struct Created: Decodable { let created: Int }
        let _: Created? = try? await api?.post("/notifications/scan", [String: String]())
        await events.refreshUnread(api)
    }
}

private struct ReminderRow: View {
    let n: AppNotification
    var onOpen: () -> Void
    var onToggleRead: () -> Void
    @State private var hovering = false

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon).font(.title3)
                .foregroundStyle(n.read ? Color.secondary : color)
                .frame(width: 22)
            VStack(alignment: .leading, spacing: 3) {
                Text(n.title)
                    .fontWeight(n.read ? .regular : .semibold)
                    .foregroundStyle(n.read ? .secondary : .primary)
                    .fixedSize(horizontal: false, vertical: true)
                if let b = n.body, !b.isEmpty {
                    Text(b).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: 6) {
                    Text(AppTime.time(n.createdAt))
                    if n.link != nil { Text("· Click to open") }
                }
                .font(.caption).foregroundStyle(.tertiary)
            }
            Spacer(minLength: 0)
            if !n.read {
                Button(action: onToggleRead) {
                    Image(systemName: hovering ? "checkmark.circle" : "circle.fill")
                        .font(hovering ? .body : .system(size: 8))
                        .foregroundStyle(Color.accentColor)
                        .frame(width: 20, height: 20)
                }
                .buttonStyle(.plain).help("Mark as read")
            }
        }
        .padding(.vertical, 4)
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
        .onHover { hovering = $0 }
        .contextMenu {
            if n.link != nil { Button("Open", action: onOpen) }
            if !n.read { Button("Mark as read", action: onToggleRead) }
        }
    }

    private var icon: String {
        switch n.kind {
        case "assignment_due": "graduationcap.fill"
        case "task_overdue": "exclamationmark.circle.fill"
        case "event_soon": "calendar"
        case "habit": "flame.fill"
        case "daily_plan": "sparkles"
        default: "bell.fill"
        }
    }

    private var color: Color {
        switch n.kind {
        case "task_overdue": .orange
        case "assignment_due": .purple
        case "habit": .green
        default: .accentColor
        }
    }
}

/// Settings → Reminders
struct NotificationSettingsSection: View {
    @Environment(\.api) private var api
    @State private var s: NotificationSettings?
    @State private var error: String?

    var body: some View {
        Section("Reminders") {
            if let b = Binding($s) {
                Toggle("Assignments and exams due soon", isOn: b.assignments)
                if b.wrappedValue.assignments {
                    Stepper("Remind \(b.wrappedValue.assignmentHoursBefore) hours before", value: b.assignmentHoursBefore, in: 1...168)
                }
                Toggle("Overdue tasks", isOn: b.overdueTasks)
                Toggle("Upcoming events and classes", isOn: b.events)
                if b.wrappedValue.events {
                    Stepper("Remind \(b.wrappedValue.eventMinutesBefore) minutes before", value: b.eventMinutesBefore, in: 1...240, step: 5)
                }
                Toggle("Habits not done yet", isOn: b.habits)
                if b.wrappedValue.habits { timeRow("Habit reminder at", b.habitReminderTime) }
                Toggle("Daily planning reminder", isOn: b.dailyPlan)
                if b.wrappedValue.dailyPlan { timeRow("Planning reminder at", b.dailyPlanTime) }
                Text("Reminders appear under the bell in the toolbar. Mac notifications, Telegram delivery and quiet hours are in Settings → Daily Assistant.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        }
        .task { s = try? await api?.get("/notifications/settings") }
        .onChange(of: s) { old, new in
            guard old != nil, let new else { return }
            Task {
                do { let _: NotificationSettings = try await api!.patch("/notifications/settings", new) }
                catch { self.error = error.localizedDescription }
            }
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
