import SwiftUI

/// Users & Permissions: everyone who has messaged the Telegram bot, what they may see, and what they tried.
/// Only reachable from this Mac app (the local API); nothing here can be changed from Telegram by anyone but you.
struct UsersView: View {
    @Environment(\.api) private var api

    @State private var users: [AssistantUser] = []
    @State private var categories: [PermissionCategory] = []
    @State private var selected: Int?
    @State private var showLog = false
    @State private var loaded = false
    @State private var error: String?
    @State private var retry: (() -> Void)?

    var body: some View {
        HSplitView {
            List {
                if loaded {
                    if users.filter({ !$0.isOwner }).isEmpty {
                        Text("Nobody else has messaged your bot yet.")
                            .font(.secondaryText).foregroundStyle(Theme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    group("Waiting for approval", "pending")
                    group("Approved (read-only)", "read_only")
                    group("Blocked", "blocked")
                    if let me = users.first(where: \.isOwner) {
                        Section("Owner") { row(me) }
                    }
                }
            }
            .themedScroll()
            .overlay {
                if !loaded {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load people",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    } else {
                        LoadingState(text: "Loading people…")
                    }
                }
            }
            .frame(minWidth: 240, idealWidth: Layout.listColumn, maxWidth: 380)

            Group {
                if let u = users.first(where: { $0.id == selected }) {
                    UserDetail(user: u, categories: categories, onChange: { await load() },
                               report: { message, again in error = message; retry = again })
                        .id(u.id)
                } else {
                    EmptyState(icon: "person.2", title: "Choose a person", message: "New people appear here after they message your Telegram bot. They can’t use the assistant until you approve them.")
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Users")
        .toolbar {
            ToolbarItem {
                Button { showLog = true } label: { Label("Access Log", systemImage: "list.bullet.rectangle") }
                    .help("Access Log: everything people tried, allowed and denied")
            }
        }
        .overlay(alignment: .top) {
            if loaded, let error {
                ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry).padding(Space.lg)
            }
        }
        .sheet(isPresented: $showLog) { AccessLogSheet(users: users, telegramUserId: nil) }
        .task {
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
        let isSelected = selected == u.id
        let handle = u.username.map { "@\($0)" } ?? "id \(String(u.telegramUserId))"
        return HStack(spacing: Space.sm) {
            Image(systemName: RoleStyle.icon(u)).foregroundStyle(isSelected ? Theme.onAccent : RoleStyle.color(u))
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(u.name).lineLimit(1)
                Text(handle)
                    .font(.captionText).foregroundStyle(isSelected ? Theme.onAccent : Theme.textSecondary).lineLimit(1)
            }
        }
        .help(u.name)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(u.name), \(handle), \(RoleStyle.label(u))")
        .selectableRow(isSelected) { selected = u.id }
    }

    private func load() async {
        guard let api else { return }
        do {
            if categories.isEmpty { categories = try await api.get("/users/categories") }
            users = try await api.get("/users")
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = loaded
                ? "Couldn’t refresh the list of people. It updates again in a moment. (\(error.localizedDescription))"
                : "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
            retry = { Task { await load() } }
        }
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
        if u.isOwner { return Theme.textSecondary }  // the Owner is no warning: neutral, the crown says it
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
    /// Shows an error in the page's banner (nil clears it), with an optional Try Again.
    let report: (String?, (() -> Void)?) -> Void

    @State private var tab = 0
    @State private var messages: [GuestMessage] = []
    @State private var log: [AccessLogEntry] = []
    @State private var historyLoaded = false
    @State private var historyError: String?
    @State private var confirmBlock = false
    @State private var scheduleShared = false
    @State private var working = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header.padding(Space.xl)
            Divider()
            Picker("Section", selection: $tab) {
                Text("Access").tag(0)
                Text("Conversation").tag(1)
                Text("Activity").tag(2)
            }
            .pickerStyle(.segmented).labelsHidden().padding(.horizontal, Space.xl).padding(.vertical, Space.md)
            ScrollView {
                Group {
                    switch tab {
                    case 0: access
                    case 1: history { conversation }
                    default: history { AccessLogList(entries: log, showUser: nil) }
                    }
                }
                .padding(Space.xl)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .task(id: user) { await loadHistory() }
        .confirmationDialog("Block \(user.name)?", isPresented: $confirmBlock) {
            Button("Block \(user.name)", role: .destructive) { Task { await act("block", "block") } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("The bot will ignore everything they send. You can unblock them later.")
        }
    }

    /// Conversation and Activity: a spinner until loaded, and a Try Again when loading failed (never "No messages").
    @ViewBuilder private func history<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        if let historyError {
            EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load \(user.name)’s history",
                       message: historyError, actionTitle: "Try Again") { Task { await loadHistory() } }
        } else if !historyLoaded {
            LoadingState()
        } else {
            content()
        }
    }

    private func loadHistory() async {
        guard let api else { return }
        scheduleShared = ((try? await api.get("/telegram/sharing")) as SharingSettings?)?.schedule == true
        do {
            async let m: [GuestMessage] = api.get("/users/\(user.id)/conversation")
            async let l: [AccessLogEntry] = api.get("/access-logs", query: ["telegram_user_id": String(user.telegramUserId)])
            (messages, log) = try await (m, l)
            historyError = nil
            historyLoaded = true
        } catch is CancellationError {
        } catch {
            historyError = "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }

    private var header: some View {
        HStack(alignment: .top, spacing: Space.lg) {
            Image(systemName: RoleStyle.icon(user)).font(.system(size: IconSize.empty)).foregroundStyle(RoleStyle.color(user))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(user.name).font(.pageTitle).textSelection(.enabled)
                Text([user.username.map { "@\($0)" }, "Telegram id \(String(user.telegramUserId))"]
                        .compactMap { $0 }.joined(separator: " · "))
                    .font(.secondaryText).foregroundStyle(Theme.textSecondary).textSelection(.enabled)
                Text(RoleStyle.label(user)).font(.secondaryText).foregroundStyle(RoleStyle.color(user))
                if let seen = user.lastSeenAt {
                    Text("Last message \(seen.formatted(.relative(presentation: .named)))")
                        .font(.captionText).foregroundStyle(Theme.textSecondary)
                }
                if user.role == "pending", let first = user.request?.firstMessage, !first.isEmpty {
                    Text("They wrote: “\(first)”").font(.secondaryText).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true).padding(.top, Space.xs)
                }
                // Under the details, not beside them, so a narrow window never squeezes the name.
                if !user.isOwner { buttons.padding(.top, Space.sm) }
            }
            Spacer(minLength: 0)
        }
    }

    @ViewBuilder private var buttons: some View {
        HStack(spacing: Space.sm) {
            switch user.role {
            case "pending":
                Button("Reject") { Task { await act("reject", "reject") } }.secondaryAction()
                Button("Block…", role: .destructive) { confirmBlock = true }.secondaryAction()
                Button("Approve") { Task { await act("approve", "approve") } }.primaryAction()
            case "read_only":
                Button("Revoke") { Task { await act("revoke", "revoke access for") } }.secondaryAction()
                Button("Block…", role: .destructive) { confirmBlock = true }.secondaryAction()
            default:
                Button("Unblock") { Task { await act("unblock", "unblock") } }.secondaryAction()
            }
            if working { ProgressView().controlSize(.small) }
        }
        .disabled(working)
        if user.role == "read_only" {
            Text("Revoke puts them back to waiting: they can’t chat until you approve them again.")
                .font(.captionText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var access: some View {
        if user.isOwner {
            Text("You have full access to everything, from the app and from Telegram. The owner is set in Settings → Telegram and can’t be changed from Telegram.")
                .font(.bodyText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: Layout.readingWidth, alignment: .leading)
        } else {
            VStack(alignment: .leading, spacing: Space.md) {
                Text("What can \(user.name) ask about?").font(.sectionTitle)
                ForEach(categories) { c in
                    let shared = scheduleShared && Self.scheduleKeys.contains(c.key) && user.categories.contains("general_ai")
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Toggle(c.label + (shared ? " (shared with everyone approved)" : ""), isOn: Binding(
                            get: { shared || user.categories.contains(c.key) },
                            set: { on in Task { await setCategory(c.key, on) } }))
                            .toggleStyle(.trailingSwitch)
                            .disabled(user.role != "read_only" || shared)
                        if shared {  // shown, not only in a tooltip on a switch that can't be used
                            Text("To choose per person, turn off “Approved people can see my schedule” in Settings → Telegram.")
                                .font(.captionText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                Text(user.role == "read_only"
                     ? "Everything is read-only: nobody but you can create, change or delete anything, or run programs. “General AI chat” lets them talk to the assistant at all; turn it off to pause just this person."
                     : "Approve them first; then choose what they can see.")
                    .font(.captionText).foregroundStyle(Theme.textSecondary).fixedSize(horizontal: false, vertical: true)
                    .padding(.top, Space.sm)
            }
            .frame(maxWidth: Layout.readingWidth, alignment: .leading)
        }
    }

    @ViewBuilder private var conversation: some View {
        if messages.isEmpty {
            EmptyState(icon: "bubble.left.and.bubble.right", title: "No messages yet",
                       message: "What \(user.name) and the assistant say to each other on Telegram appears here.")
        } else {
            LazyVStack(alignment: .leading, spacing: Space.md) {
                ForEach(Array(messages.enumerated()), id: \.offset) { _, m in
                    let fromUser = m.role == "user"
                    VStack(alignment: fromUser ? .leading : .trailing, spacing: Space.xxs) {
                        Text(fromUser ? user.name : "Assistant")
                            .font(.captionText.weight(.semibold)).foregroundStyle(Theme.textSecondary)
                        Text(m.content).font(.bodyText).textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(Space.md)
                            .background(fromUser ? Theme.surfaceSecondary : Theme.selected,
                                        in: RoundedRectangle(cornerRadius: Radius.md, style: .continuous))
                        Text(m.createdAt.formatted(date: .abbreviated, time: .shortened))
                            .font(.smallText).foregroundStyle(Theme.textMuted)
                    }
                    .frame(maxWidth: Layout.readingWidth, alignment: fromUser ? .leading : .trailing)
                    .accessibilityElement(children: .combine)
                    .frame(maxWidth: .infinity, alignment: fromUser ? .leading : .trailing)
                }
            }
        }
    }

    private static let scheduleKeys: Set<String> = ["calendar_details", "calendar_availability"]

    /// `verb` names the action in an error: "Couldn’t approve Sam."
    private func act(_ op: String, _ verb: String) async {
        guard let api else { return }
        working = true
        defer { working = false }
        do {
            let _: AssistantUser = try await api.post("/users/\(user.id)/\(op)", [String: String]())
            report(nil, nil)
            await onChange()
        } catch {
            report("Couldn’t \(verb) \(user.name). Try again in a moment. (\(error.localizedDescription))",
                   { Task { await act(op, verb) } })
        }
    }

    private func setCategory(_ key: String, _ on: Bool) async {
        guard let api else { return }
        var set = Set(user.categories)
        if on { set.insert(key) } else { set.remove(key) }
        struct Body: Encodable { let categories: [String] }
        do {
            let _: AssistantUser = try await api.put("/users/\(user.id)/permissions", Body(categories: set.sorted()))
            report(nil, nil)
            await onChange()
        } catch {
            report("Couldn’t change what \(user.name) can ask about. Try again in a moment. (\(error.localizedDescription))",
                   { Task { await setCategory(key, on) } })
        }
    }
}

/// A list of access-log entries (allowed in green, denied in red).
struct AccessLogList: View {
    let entries: [AccessLogEntry]
    let showUser: [Int64: String]?

    var body: some View {
        if entries.isEmpty {
            EmptyState(icon: "list.bullet.rectangle", title: "Nothing recorded yet",
                       message: "Every request someone makes on Telegram, allowed or denied, appears here.")
        } else {
            LazyVStack(alignment: .leading, spacing: Space.sm) {
                ForEach(Array(entries.enumerated()), id: \.offset) { _, e in
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Image(systemName: e.allowed ? "checkmark.circle.fill" : "xmark.octagon.fill")
                            .foregroundStyle(e.allowed ? Theme.success : Theme.danger)
                            .accessibilityLabel(e.allowed ? "Allowed" : "Denied")
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            HStack(spacing: Space.sm) {
                                if let showUser {
                                    Text(e.telegramUserId.flatMap { showUser[$0] } ?? (e.telegramUserId.map { String($0) } ?? "This Mac"))
                                        .fontWeight(.semibold)
                                }
                                Text(Self.describe(e.operation))
                            }
                            Text(e.reason + (e.category.map { " · \($0.replacingOccurrences(of: "_", with: " "))" } ?? ""))
                                .font(.captionText).foregroundStyle(Theme.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: Space.sm)
                        Text(e.createdAt.formatted(date: .abbreviated, time: .shortened))
                            .font(.captionText).foregroundStyle(Theme.textSecondary).fixedSize()
                    }
                    .accessibilityElement(children: .combine)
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
    @State private var loaded = false
    @State private var error: String?

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("Access Log").font(.title3.weight(.semibold))
                Spacer()
                Toggle("Denied only", isOn: $deniedOnly).toggleStyle(.switch).controlSize(.small)
            }
            .padding(Space.lg)
            Divider()
            ScrollView {
                Group {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load the access log",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                    } else if !loaded {
                        LoadingState()
                    } else {
                        AccessLogList(entries: entries, showUser: Dictionary(users.map { ($0.telegramUserId, $0.name) },
                                                                             uniquingKeysWith: { a, _ in a }))
                    }
                }
                .padding(Space.lg)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            HStack {
                Text("Newest first · last 500 entries").font(.captionText).foregroundStyle(Theme.textSecondary)
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding(Space.lg)
        }
        .frame(width: 680, height: 560)
        .task(id: deniedOnly) { await load() }
    }

    private func load() async {
        guard let api else { return }
        do {
            entries = try await api.get("/access-logs", query: ["denied_only": deniedOnly ? "true" : "false", "limit": "500"])
            error = nil
            loaded = true
        } catch is CancellationError {
        } catch {
            self.error = "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }
}
