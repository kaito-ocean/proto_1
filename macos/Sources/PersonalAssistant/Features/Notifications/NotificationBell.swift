import SwiftUI

/// Toolbar bell with unread count. Reminders are created by the backend every minute.
struct NotificationBell: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var open: (SidebarItem) -> Void

    @State private var unread = 0
    @State private var items: [AppNotification] = []
    @State private var showing = false

    var body: some View {
        Button { showing.toggle() } label: {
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
        .help(unread > 0 ? "\(unread) unread reminders" : "Reminders")
        .popover(isPresented: $showing, arrowEdge: .bottom) { list }
        .task(id: events.dataVersion) { await refreshCount() }
        .task {  // poll gently; reminders are created in the background
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(30))
                await refreshCount()
            }
        }
        .onChange(of: showing) { _, open in if open { Task { await loadItems() } } }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Reminders").font(.headline)
                Spacer()
                if unread > 0 { Button("Mark all read") { Task { await markAll() } }.buttonStyle(.link) }
            }
            .padding(12)
            Divider()
            if items.isEmpty {
                Text("Nothing yet. Upcoming assignments, overdue tasks, events and habit reminders show up here.")
                    .font(.callout).foregroundStyle(.secondary).padding(16)
            } else {
                ScrollView {
                    VStack(spacing: 0) {
                        ForEach(items) { n in
                            Button { Task { await tap(n) } } label: { row(n) }.buttonStyle(.plain)
                            Divider()
                        }
                    }
                }
                .frame(maxHeight: 420)
            }
        }
        .frame(width: 360)
    }

    private func row(_ n: AppNotification) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon(n.kind)).foregroundStyle(n.read ? Color.secondary : Color.accentColor).frame(width: 18)
            VStack(alignment: .leading, spacing: 2) {
                Text(n.title).fontWeight(n.read ? .regular : .semibold).foregroundStyle(n.read ? .secondary : .primary)
                if let b = n.body, !b.isEmpty { Text(b).font(.caption).foregroundStyle(.secondary) }
                Text(n.createdAt.relativeDue).font(.caption2).foregroundStyle(.tertiary)
            }
            Spacer()
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
        .contentShape(Rectangle())
    }

    private func icon(_ kind: String) -> String {
        switch kind {
        case "assignment_due": "graduationcap"
        case "task_overdue": "exclamationmark.circle"
        case "event_soon": "calendar"
        case "habit": "flame"
        case "daily_plan": "sparkles"
        default: "bell"
        }
    }

    private func refreshCount() async {
        struct Count: Decodable { let count: Int }
        if let c: Count = try? await api?.get("/notifications/unread_count") { unread = c.count }
    }

    private func loadItems() async {
        items = (try? await api?.get("/notifications", query: ["limit": "50"])) ?? []
    }

    private func tap(_ n: AppNotification) async {
        let _: AppNotification? = try? await api?.post("/notifications/\(n.id)/read", [String: String]())
        showing = false
        await refreshCount()
        if let link = n.link, let item = SidebarItem(rawValue: link) { open(item) }
    }

    private func markAll() async {
        struct OK: Decodable { let ok: Bool }
        let _: OK? = try? await api?.post("/notifications/read_all", [String: String]())
        await refreshCount()
        await loadItems()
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
                    Stepper("Remind \(b.wrappedValue.eventMinutesBefore) minutes before", value: b.eventMinutesBefore, in: 5...120, step: 5)
                }
                Toggle("Habits not done yet", isOn: b.habits)
                if b.wrappedValue.habits { timeRow("Habit reminder at", b.habitReminderTime) }
                Toggle("Daily planning reminder", isOn: b.dailyPlan)
                if b.wrappedValue.dailyPlan { timeRow("Planning reminder at", b.dailyPlanTime) }
                Text("Reminders appear under the bell in the toolbar. Desktop notifications can be added later.")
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
                return Calendar.current.date(bySettingHour: p.first ?? 8, minute: p.last ?? 0, second: 0, of: .now)!
            },
            set: {
                let c = Calendar.current.dateComponents([.hour, .minute], from: $0)
                value.wrappedValue = String(format: "%02d:%02d", c.hour!, c.minute!)
            }), displayedComponents: .hourAndMinute)
    }
}
