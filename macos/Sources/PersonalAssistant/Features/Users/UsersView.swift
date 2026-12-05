import SwiftUI

/// Users & Permissions: everyone who has messaged the Telegram bot, what they may see, and what they tried.
/// Only reachable from this Mac app (the local API); nothing here can be changed from Telegram by anyone but you.
struct UsersView: View {
    @Environment(\.api) private var api

    @State private var users: [AssistantUser] = []
    @State private var categories: [PermissionCategory] = []
    @State private var selected: Int?
    @State private var showLog = false
    @State private var error: String?

    var body: some View {
        HSplitView {
            List {
                if users.filter({ !$0.isOwner }).isEmpty {
                    Text("Nobody else has messaged your bot yet.").foregroundStyle(.secondary)
                }
                group("Waiting for approval", "pending")
                group("Approved (read-only)", "read_only")
                group("Blocked", "blocked")
                if let me = users.first(where: \.isOwner) {
                    Section("Owner") { row(me) }
                }
            }
            .themedScroll()
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)

            Group {
                if let u = users.first(where: { $0.id == selected }) {
                    UserDetail(user: u, categories: categories, onChange: { await load() }, error: $error)
                        .id(u.id)
                } else {
                    EmptyState(icon: "person.2", title: "Select a person", message: "New people appear here after they message your Telegram bot. They can't use the assistant until you approve them.")
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Users")
        .toolbar {
            ToolbarItem {
                Button { showLog = true } label: { Label("Access log", systemImage: "list.bullet.rectangle") }
                    .help("Everything people tried, allowed and denied")
            }
        }
        .overlay(alignment: .top) {
            if let error { ErrorBanner(message: error) { self.error = nil }.padding() }
        }
        .sheet(isPresented: $showLog) { AccessLogSheet(users: users, telegramUserId: nil) }
        .task {
            categories = (try? await api?.get("/users/categories")) ?? []
            while !Task.isCancelled {  // new requests can arrive any time
                await load()
                try? await Task.sleep(for: .seconds(15))
            }
        }
    }

    @ViewBuilder private func group(_ title: String, _ role: String) -> some View {
        let list = users.filter { !$0.isOwner && $0.role == role }
        if !list.isEmpty {
            Section("\(title) · \(list.count)") { ForEach(list) { row($0) } }
        }
    }

    private func row(_ u: AssistantUser) -> some View {
        HStack(spacing: Space.sm) {
            Image(systemName: RoleStyle.icon(u)).foregroundStyle(RoleStyle.color(u))
            VStack(alignment: .leading, spacing: 1) {
                Text(u.name).lineLimit(1)
                Text(u.username.map { "@\($0)" } ?? "id \(String(u.telegramUserId))")
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
        }
        .selectableRow(selected == u.id) { selected = u.id }
    }

    private func load() async {
        guard let api else { return }
        do { users = try await api.get("/users") } catch { self.error = error.localizedDescription }
    }
}

enum RoleStyle {
    static func icon(_ u: AssistantUser) -> String {
        if u.isOwner { return "crown.fill" }
        switch u.role {
        case "pending": return "hourglass"
        case "read_only": return "person.crop.circle.badge.checkmark"
        default: return "nosign"
        }
    }

    static func color(_ u: AssistantUser) -> Color {
        if u.isOwner { return Theme.warning }
        switch u.role {
        case "pending": return Theme.warning
        case "read_only": return Theme.success
        default: return Theme.danger
        }
    }

    static func label(_ u: AssistantUser) -> String {
        if u.isOwner { return "Owner (full access)" }
        switch u.role {
        case "pending": return "Waiting for your approval"
        case "read_only": return "Approved · read-only"
        default: return "Blocked · ignored by the bot"
        }
    }
}

private struct UserDetail: View {
    @Environment(\.api) private var api
    let user: AssistantUser
    let categories: [PermissionCategory]
    let onChange: () async -> Void
    @Binding var error: String?

    @State private var tab = 0
    @State private var messages: [GuestMessage] = []
    @State private var log: [AccessLogEntry] = []
    @State private var confirmBlock = false
    @State private var scheduleShared = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header.padding(Space.xl)
            Divider()
            Picker("", selection: $tab) {
                Text("Access").tag(0)
                Text("Conversation").tag(1)
                Text("Activity").tag(2)
            }
            .pickerStyle(.segmented).labelsHidden().padding(.horizontal, Space.xl).padding(.vertical, Space.md)
            ScrollView {
                Group {
                    switch tab {
                    case 0: access
                    case 1: conversation
                    default: AccessLogList(entries: log, showUser: nil)
                    }
                }
                .padding(Space.xl)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .task(id: user) {
            scheduleShared = ((try? await api?.get("/telegram/sharing")) as SharingSettings?)?.schedule == true
            messages = (try? await api?.get("/users/\(user.id)/conversation")) ?? []
            log = (try? await api?.get("/access-logs", query: ["telegram_user_id": String(user.telegramUserId)])) ?? []
        }
        .confirmationDialog("Block \(user.name)?", isPresented: $confirmBlock) {
            Button("Block", role: .destructive) { Task { await act("block") } }
        } message: {
            Text("The bot will ignore everything they send. You can unblock them later.")
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: Space.lg) {
            Image(systemName: RoleStyle.icon(user)).font(.system(size: 30)).foregroundStyle(RoleStyle.color(user))
                .frame(width: 40)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(user.name).font(.title2.weight(.semibold))
                Text([user.username.map { "@\($0)" }, "Telegram id \(String(user.telegramUserId))"]
                        .compactMap { $0 }.joined(separator: " · "))
                    .font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                Text(RoleStyle.label(user)).font(.callout).foregroundStyle(RoleStyle.color(user))
                if let seen = user.lastSeenAt {
                    Text("Last message \(seen.formatted(.relative(presentation: .named)))").font(.caption).foregroundStyle(.secondary)
                }
                if user.role == "pending", let first = user.request?.firstMessage, !first.isEmpty {
                    Text("They wrote: “\(first)”").font(.callout).padding(.top, Space.xs)
                }
            }
            Spacer()
            if !user.isOwner { buttons }
        }
    }

    @ViewBuilder private var buttons: some View {
        HStack {
            switch user.role {
            case "pending":
                Button("Reject") { Task { await act("reject") } }
                Button("Block…", role: .destructive) { confirmBlock = true }
                Button("Approve") { Task { await act("approve") } }.primaryAction()
            case "read_only":
                Button("Revoke") { Task { await act("revoke") } }
                    .help("Back to waiting: they can't chat until you approve them again")
                Button("Block…", role: .destructive) { confirmBlock = true }
            default:
                Button("Unblock") { Task { await act("unblock") } }
            }
        }
    }

    @ViewBuilder private var access: some View {
        if user.isOwner {
            Text("You have full access to everything, from the app and from Telegram. The owner is set in Settings → Telegram and can't be changed from Telegram.")
                .foregroundStyle(.secondary)
        } else {
            VStack(alignment: .leading, spacing: Space.md) {
                Text("What can \(user.name) ask about?").font(.headline)
                ForEach(categories) { c in
                    let shared = scheduleShared && Self.scheduleKeys.contains(c.key) && user.categories.contains("general_ai")
                    Toggle(c.label + (shared ? " (shared with everyone approved)" : ""), isOn: Binding(
                        get: { shared || user.categories.contains(c.key) },
                        set: { on in Task { await setCategory(c.key, on) } }))
                        .toggleStyle(.trailingSwitch)
                        .disabled(user.role != "read_only" || shared)
                        .help(shared ? "Turn off “Approved people can see my schedule” in Settings → Telegram to choose per person" : "")
                }
                Text(user.role == "read_only"
                     ? "Everything is read-only: nobody but you can create, change or delete anything, or run programs. \"General AI chat\" lets them talk to the assistant at all; turn it off to pause just this person."
                     : "Approve them first; then choose what they can see.")
                    .font(.caption).foregroundStyle(.secondary).padding(.top, Space.sm)
            }
        }
    }

    @ViewBuilder private var conversation: some View {
        if messages.isEmpty {
            Text("No messages yet.").foregroundStyle(.secondary)
        } else {
            LazyVStack(alignment: .leading, spacing: Space.md) {
                ForEach(Array(messages.enumerated()), id: \.offset) { _, m in
                    VStack(alignment: m.role == "user" ? .leading : .trailing, spacing: Space.xxs) {
                        Text(m.role == "user" ? user.name : "Assistant").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        Text(m.content).textSelection(.enabled)
                            .padding(Space.md)
                            .background(m.role == "user" ? Color.secondary.opacity(0.12) : Theme.accent.opacity(0.15),
                                        in: RoundedRectangle(cornerRadius: Radius.md))
                        Text(m.createdAt.formatted(date: .abbreviated, time: .shortened)).font(.caption2).foregroundStyle(.tertiary)
                    }
                    .frame(maxWidth: .infinity, alignment: m.role == "user" ? .leading : .trailing)
                }
            }
        }
    }

    private static let scheduleKeys: Set<String> = ["calendar_details", "calendar_availability"]

    private func act(_ op: String) async {
        guard let api else { return }
        do {
            let _: AssistantUser = try await api.post("/users/\(user.id)/\(op)", [String: String]())
            error = nil
            await onChange()
        } catch { self.error = error.localizedDescription }
    }

    private func setCategory(_ key: String, _ on: Bool) async {
        guard let api else { return }
        var set = Set(user.categories)
        if on { set.insert(key) } else { set.remove(key) }
        struct Body: Encodable { let categories: [String] }
        do {
            let _: AssistantUser = try await api.put("/users/\(user.id)/permissions", Body(categories: set.sorted()))
            await onChange()
        } catch { self.error = error.localizedDescription }
    }
}

/// A list of access-log entries (allowed in green, denied in red).
struct AccessLogList: View {
    let entries: [AccessLogEntry]
    let showUser: [Int64: String]?

    var body: some View {
        if entries.isEmpty {
            Text("Nothing recorded yet.").foregroundStyle(.secondary)
        } else {
            LazyVStack(alignment: .leading, spacing: Space.sm) {
                ForEach(Array(entries.enumerated()), id: \.offset) { _, e in
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Image(systemName: e.allowed ? "checkmark.circle.fill" : "xmark.octagon.fill")
                            .foregroundStyle(e.allowed ? Theme.success : Theme.danger)
                        VStack(alignment: .leading, spacing: 1) {
                            HStack(spacing: Space.sm) {
                                if let showUser {
                                    Text(e.telegramUserId.flatMap { showUser[$0] } ?? (e.telegramUserId.map { String($0) } ?? "This Mac"))
                                        .fontWeight(.semibold)
                                }
                                Text(Self.describe(e.operation))
                            }
                            Text(e.reason + (e.category.map { " · \($0.replacingOccurrences(of: "_", with: " "))" } ?? ""))
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(e.createdAt.formatted(date: .abbreviated, time: .shortened)).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    static func describe(_ op: String) -> String {
        let parts = op.split(separator: ":", maxSplits: 2).map(String.init)
        switch parts.first {
        case "chat": return "Sent a message"
        case "tool": return "Assistant used \(parts.dropFirst().first?.replacingOccurrences(of: "_", with: " ") ?? "a tool")"
        case "command": return "Command \(parts.dropFirst().first ?? "")"
        case "button": return "Pressed a button"
        case "admin": return "Admin: \(parts.dropFirst().first?.replacingOccurrences(of: "_", with: " ") ?? "")"
        default: return op
        }
    }
}

/// Everyone's access log, with a "denied only" filter.
struct AccessLogSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let users: [AssistantUser]
    let telegramUserId: Int64?

    @State private var entries: [AccessLogEntry] = []
    @State private var deniedOnly = false

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("Access log").font(.title3.weight(.semibold))
                Spacer()
                Toggle("Denied only", isOn: $deniedOnly).toggleStyle(.switch).controlSize(.small)
            }
            .padding()
            Divider()
            ScrollView {
                AccessLogList(entries: entries, showUser: Dictionary(users.map { ($0.telegramUserId, $0.name) },
                                                                     uniquingKeysWith: { a, _ in a }))
                    .padding()
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            HStack {
                Text("Newest first · last 500 entries").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding()
        }
        .frame(width: 680, height: 560)
        .task(id: deniedOnly) {
            entries = (try? await api?.get("/access-logs", query: ["denied_only": deniedOnly ? "true" : "false", "limit": "500"])) ?? []
        }
    }
}
