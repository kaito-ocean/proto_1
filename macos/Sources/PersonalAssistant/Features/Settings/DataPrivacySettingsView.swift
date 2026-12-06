import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct DataInfo: Codable, Sendable {
    struct Backup: Codable, Sendable, Hashable { var name: String; var bytes: Int; var created: String }
    var dataDir: String
    var database: String
    var databaseBytes: Int
    var documentsBytes: Int
    var lecturesBytes: Int
    var backupsBytes: Int
    var counts: [String: Int]
    var backups: [Backup]
    var restorePending: Bool
}

/// Settings → Data & Storage: where data lives, export, backups and restore.
struct DataSettingsSection: View {
    @Environment(\.api) private var api
    @Environment(BackendManager.self) private var backend
    @State private var info: DataInfo?
    @State private var working: String?
    @State private var message: String?
    @State private var error: String?
    @State private var confirmRestore: URL?
    @State private var loadError: String?

    /// Record names as the backend counts them, with their singular and plural.
    private static let recordNames: [(String, String, String)] = [
        ("tasks", "task", "tasks"), ("notes", "note", "notes"), ("courses", "course", "courses"),
        ("assignments", "assignment", "assignments"), ("habits", "habit", "habits"), ("goals", "goal", "goals"),
        ("conversations", "conversation", "conversations"),
    ]

    var body: some View {
        Section {
            if let i = info {
                LabeledContent("Data folder") {
                    Button(i.dataDir) { NSWorkspace.shared.open(URL(filePath: i.dataDir)) }
                        .buttonStyle(.link).lineLimit(1).truncationMode(.middle)
                        .help("Open \(i.dataDir) in Finder")
                }
                LabeledContent("Database", value: size(i.databaseBytes))
                LabeledContent("Documents", value: size(i.documentsBytes))
                LabeledContent("Lecture recordings", value: size(i.lecturesBytes))
                LabeledContent("Backups", value: i.backups.isEmpty ? "None yet"
                               : String(AttributedString(localized: "^[\(i.backups.count) backup](inflect: true)").characters)
                                 + " · \(size(i.backupsBytes))")
                LabeledContent("Records") {
                    Text(Self.recordNames
                        .compactMap { key, one, many in i.counts[key].map { "\($0) \($0 == 1 ? one : many)" } }
                        .joined(separator: " · "))
                        .foregroundStyle(.secondary).multilineTextAlignment(.trailing)
                }
            } else if let loadError {
                ErrorBanner(message: loadError, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading storage details…")
            }
        } header: {
            Text("Storage")
        } footer: {
            Text("Everything is stored on this Mac. Saved keys (Google, Canvas, Notion, Telegram) are in the macOS Keychain, not in this folder.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await load() }

        Section {
            HStack {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text("Export your data")
                    Text("Tasks, events, classes, assignments, notes, habits, goals, chats and more as one JSON file.")
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Spacer()
                Button(working == "export" ? "Exporting…" : "Export…") { Task { await export() } }.disabled(working != nil)
            }
            HStack {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text("Back up the database")
                    Text("A complete copy you can restore later. The last 10 are kept in the backups folder.")
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Spacer()
                Button(working == "backup" ? "Backing up…" : "Back Up Now") { Task { await backup() } }.disabled(working != nil)
            }
            if let i = info, !i.backups.isEmpty {
                ForEach(i.backups.prefix(5), id: \.self) { b in
                    let when = DateParsing.parse(b.created)?.formatted(date: .abbreviated, time: .shortened)
                        ?? b.created.replacingOccurrences(of: "T", with: " ")
                    HStack {
                        Image(systemName: "externaldrive").foregroundStyle(.secondary).accessibilityHidden(true)
                        Text(when).monospacedDigit()
                        Text(size(b.bytes)).foregroundStyle(.secondary)
                        Spacer()
                        Button("Save a Copy…") { Task { await saveCopy(b) } }.buttonStyle(.link)
                            .accessibilityLabel("Save a copy of the backup from \(when)…")
                    }
                    .font(.secondaryText)
                }
                if i.backups.count > 5 {
                    Text("\(i.backups.count - 5) more in the backups folder").font(.captionText).foregroundStyle(.secondary)
                }
                Button("Show Backups in Finder") {
                    NSWorkspace.shared.open(URL(filePath: i.dataDir).appending(path: "backups"))
                }
                .buttonStyle(.link)
            }
            HStack {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text("Restore from a backup")
                    if info?.restorePending == true {
                        Label("A backup is ready. Quit and reopen proto_1 to finish restoring.", systemImage: "exclamationmark.triangle")
                            .font(.captionText).foregroundStyle(Theme.warning)
                    } else {
                        Text("Replaces all current data at the next start. The current data is kept as a backup first.")
                            .font(.captionText).foregroundStyle(.secondary)
                    }
                }
                Spacer()
                if info?.restorePending == true {
                    Button("Cancel Restore") { Task { await cancelRestore() } }
                } else {
                    Button("Restore…") { pickBackup() }.disabled(working != nil)
                }
            }
            SaveStatus(message: message, error: error, onDismiss: { error = nil })
        } header: {
            Text("Export, backup and restore")
        }
        .confirmationDialog("Restore from “\(confirmRestore?.lastPathComponent ?? "")”?",
                            isPresented: Binding(get: { confirmRestore != nil }, set: { if !$0 { confirmRestore = nil } }),
                            titleVisibility: .visible) {
            Button("Restore at Next Start", role: .destructive) { if let u = confirmRestore { Task { await restore(u) } } }
        } message: {
            Text("All current data will be replaced by the backup when proto_1 next starts. Your current data is saved as a backup first, so this can be undone.")
        }
    }

    private func size(_ b: Int) -> String { ByteCountFormatter.string(fromByteCount: Int64(b), countStyle: .file) }

    private func load() async {
        do { info = try await api?.get("/data/info"); loadError = nil }
        catch {
            if info == nil { loadError = "Couldn’t load the storage details. Try again in a moment. (\(error.localizedDescription))" }
        }
    }

    private func export() async {
        guard let api else { return }
        working = "export"
        defer { working = nil }
        do {
            let data = try await api.data("/data/export")
            let panel = NSSavePanel()
            panel.nameFieldStringValue = "proto_1 export \(DayString.from(.now)).json"
            panel.allowedContentTypes = [.json]
            guard panel.runModal() == .OK, let url = panel.url else { return }
            try data.write(to: url, options: .atomic)
            message = "Exported to \(url.lastPathComponent)"
            error = nil
        } catch { self.error = "Couldn’t export your data. Try again, or choose another folder. (\(error.localizedDescription))" }
    }

    private func backup() async {
        guard let api else { return }
        working = "backup"
        defer { working = nil }
        struct R: Decodable { let name: String; let bytes: Int }
        do {
            let r: R = try await api.post("/data/backup", [String: String]())
            message = "Backed up (\(size(r.bytes)))"
            error = nil
            await load()
        } catch { self.error = "Couldn’t back up the database. Check there’s free disk space, then try again. (\(error.localizedDescription))" }
    }

    private func saveCopy(_ b: DataInfo.Backup) async {
        guard let api else { return }
        do {
            let data = try await api.data("/data/backups/\(b.name)")
            let panel = NSSavePanel()
            panel.nameFieldStringValue = b.name
            guard panel.runModal() == .OK, let url = panel.url else { return }
            try data.write(to: url, options: .atomic)
            message = "Saved \(url.lastPathComponent)"
            error = nil
        } catch { self.error = "Couldn’t save a copy of the backup. Try again, or choose another folder. (\(error.localizedDescription))" }
    }

    private func pickBackup() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.data]
        panel.message = "Choose a proto_1 backup (.db)"
        if let dir = info?.dataDir { panel.directoryURL = URL(filePath: dir).appending(path: "backups") }
        guard panel.runModal() == .OK, let url = panel.url else { return }
        confirmRestore = url
    }

    private func restore(_ url: URL) async {
        guard let api else { return }
        working = "restore"
        defer { working = nil }
        struct R: Decodable { let message: String }
        do {
            let data = try Data(contentsOf: url)
            let r: R = try await api.upload("/data/restore", data: data, filename: url.lastPathComponent)
            message = r.message
            error = nil
            await load()
        } catch { self.error = "Couldn’t prepare the restore. Choose a proto_1 backup (.db) and try again. (\(error.localizedDescription))" }
    }

    private func cancelRestore() async {
        struct R: Decodable { let staged: Bool }
        do { let _: R = try await api!.deleting("/data/restore"); message = "Restore cancelled"; error = nil; await load() }
        catch { self.error = "Couldn’t cancel the restore. Try again in a moment. (\(error.localizedDescription))" }
    }
}

/// Settings → Privacy & Security: which keys are saved (never their values), who can use the assistant, and
/// what stays on this Mac.
struct PrivacySettingsSection: View {
    @Environment(\.api) private var api
    @State private var users: [AssistantUser]?
    @State private var usersFailed = false
    @State private var sharing: SharingSettings?
    @State private var showLog = false
    @State private var keys: [(String, Bool)] = []

    var body: some View {
        Section {
            ForEach(keys, id: \.0) { name, saved in
                LabeledContent(name) {
                    Label(saved ? "Saved in Keychain" : "Not set", systemImage: saved ? "lock.fill" : "lock.open")
                        .foregroundStyle(saved ? Theme.success : .secondary)
                }
            }
        } header: {
            Text("Saved keys")
        } footer: {
            Text("Keys are stored encrypted in your macOS Keychain and only given to proto_1's local backend. They are never shown, logged or stored in the database. Remove or replace them on each integration's page.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .onAppear {
            keys = [("Google Calendar", KeychainStore.exists(.googleRefreshToken)),
                    ("Canvas LMS", KeychainStore.exists(.canvasCredentials)),
                    ("Notion", KeychainStore.exists(.notionToken)),
                    ("Telegram bot", KeychainStore.exists(.telegramBotToken))]
        }

        Section {
            if let users {
                let approved = users.filter { $0.role == "read_only" }.count
                let waiting = users.filter { $0.role == "pending" }.count
                let blocked = users.filter { $0.role == "blocked" }.count
                LabeledContent("People with access", value: "\(approved) approved · \(waiting) waiting · \(blocked) blocked")
            } else if usersFailed {
                ErrorBanner(message: "Couldn’t load who has access. Try again in a moment.", onRetry: { Task { await loadAccess() } })
            } else {
                LabeledContent("People with access", value: "Loading…")
            }
            if let s = sharing {
                LabeledContent("Your schedule is shared with",
                               value: !s.schedule ? "Nobody" : s.scheduleEveryone == true ? "Everyone who messages the bot"
                                    : "Approved people" + (s.scheduleInGroups == true ? " (also in groups)" : ""))
            }
            HStack {
                Text("Every access decision is logged (without message content).").font(.captionText).foregroundStyle(.secondary)
                Spacer()
                Button("Show Access Log…") { showLog = true }
            }
        } header: {
            Text("Telegram access")
        } footer: {
            Text("Approve, block or limit people in Users (sidebar). Sharing options are in Settings → Telegram.")
                .font(.captionText).foregroundStyle(.secondary)
        }
        .task { await loadAccess() }
        .sheet(isPresented: $showLog) { AccessLogSheet(users: users ?? [], telegramUserId: nil) }

        Section("On this Mac") {
            Label("The backend only accepts connections from this Mac, with a secret that changes every launch.", systemImage: "network.badge.shield.half.filled")
            Label("The AI runs in Ollama on this Mac; no chat is sent to an AI company.", systemImage: "cpu")
            Label("Google, Canvas, Notion and Telegram only receive what each feature needs.", systemImage: "arrow.left.arrow.right")
        }
        .font(.secondaryText)
    }

    private func loadAccess() async {
        guard let api else { return }
        usersFailed = false
        do { users = try await api.get("/users") } catch { usersFailed = true }
        sharing = try? await api.get("/telegram/sharing")
    }
}
