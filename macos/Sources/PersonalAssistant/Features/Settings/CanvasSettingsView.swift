import SwiftUI

/// Settings → Canvas: school address + access token (Keychain), connection test, sync now, sync interval.
/// Read-only: sudoAI never submits, edits or messages anything in Canvas.
struct CanvasSettingsSection: View {
    @Environment(\.api) private var api
    @State private var status: CanvasStatus?
    @State private var urlField = ""
    @State private var tokenField = ""
    @State private var working: String?
    @State private var error: String?
    @State private var info: String?
    @State private var confirmRemove = false

    private let intervals = [15, 30, 60, 120, 360, 1440]

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.configured == true && status?.error == nil)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing)
                }
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
            if let info { Text(info).font(.caption).foregroundStyle(.secondary) }
            TextField("Canvas address", text: $urlField, prompt: Text("https://yourschool.instructure.com"))
                .textFieldStyle(.roundedBorder)
            HStack {
                SecureField("Access token", text: $tokenField,
                            prompt: Text(status?.configured == true ? "Paste a new token to replace it" : "Paste your Canvas access token"))
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                    .frame(minWidth: 260, maxWidth: .infinity)
                    .onSubmit { Task { await save() } }
                Button(working == "save" ? "Checking…" : "Save & Test") { Task { await save() } }
                    .disabled(urlField.trimmingCharacters(in: .whitespaces).isEmpty
                              || tokenField.trimmingCharacters(in: .whitespaces).isEmpty || working != nil)
            }
            if status?.configured == true {
                HStack {
                    Button(working == "sync" ? "Syncing…" : "Sync Now") { Task { await sync(syllabus: false) } }
                        .disabled(working != nil || status?.syncing == true)
                    Button("Refresh Syllabuses") { Task { await sync(syllabus: true) } }
                        .disabled(working != nil || status?.syncing == true)
                    Button("Test Connection") { Task { await refresh(live: true) } }
                        .disabled(working != nil)
                    Spacer()
                    Button("Remove…", role: .destructive) { confirmRemove = true }
                }
                Picker("Sync automatically every", selection: Binding(
                    get: { status?.syncMinutes ?? 30 },
                    set: { m in Task { await setInterval(m) } })) {
                    ForEach(intervals, id: \.self) { m in Text(m < 60 ? "\(m) minutes" : (m == 60 ? "hour" : "\(m / 60) hours")).tag(m) }
                }
                Toggle("Copy courses and assignments into the School page", isOn: Binding(
                    get: { status?.schoolMirror ?? true },
                    set: { on in Task { await setMirror(on) } }))
                    .help("After each sync, Canvas courses and assignments appear on the School page, the dashboard and in reminders. Your edits there are kept until Canvas changes that field. Submitted work is ticked off automatically.")
                Toggle("Show Canvas classes and exams in my schedule", isOn: Binding(
                    get: { status?.inSchedule ?? true },
                    set: { on in Task { await setInSchedule(on) } }))
                    .help("Canvas calendar events appear in Calendar and count as busy time for free-time answers. Events you already have in Google Calendar aren't counted twice.")
                if let c = status?.counts {
                    LabeledContent("Synced") {
                        Text("\(c.courses) courses · \(c.assignments) assignments · \(c.events) events · \(c.syllabuses) syllabuses")
                            .foregroundStyle(.secondary)
                    }
                }
            }
            Text("In Canvas: Account → Settings → Approved Integrations → + New Access Token. The token is saved in your Mac's Keychain and given only to sudoAI's local backend. sudoAI only reads Canvas: it never submits work, changes grades or sends messages. Setup guide: docs/CANVAS_SETUP.md.")
                .font(.caption).foregroundStyle(.secondary)
        } header: {
            Text("Canvas LMS")
        }
        .task {
            urlField = CanvasSecrets.load()?.baseUrl ?? ""
            await refresh(live: false)
            if urlField.isEmpty { urlField = status?.baseUrl ?? "" }
        }
        .confirmationDialog("Remove Canvas?", isPresented: $confirmRemove) {
            Button("Remove token, keep synced data") { Task { await remove(forget: false) } }
            Button("Remove token and synced data", role: .destructive) { Task { await remove(forget: true) } }
        } message: {
            Text("The token is deleted from your Keychain. Nothing in Canvas changes. To fully revoke it, also delete it in Canvas → Account → Settings.")
        }
    }

    private var statusText: String {
        guard let s = status else { return "Checking…" }
        if !s.configured { return "Not connected" }
        if let e = s.error { return e }
        if s.syncing { return "Syncing…" }
        let who = s.userName.map { "Connected as \($0)" } ?? "Connected"
        guard let last = s.lastSync else { return who + " · not synced yet" }
        if last.status == "error" { return "Last sync failed: \(last.error ?? "unknown error")" }
        let when = s.lastSuccessfulSync?.finishedAt.flatMap(DateParsing.parse).map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "—"
        return who + " · last sync \(when)" + (last.status == "partial" ? " (some items couldn't be read)" : "")
    }

    private func refresh(live: Bool) async {
        do {
            status = try await api?.get("/canvas/status", query: ["live": live ? "true" : "false"])
            if live, status?.error == nil { info = "Connection OK." }
        } catch { self.error = error.localizedDescription }
    }

    private func save() async {
        guard let api else { return }
        let url = urlField.trimmingCharacters(in: .whitespacesAndNewlines)
        let token = tokenField.trimmingCharacters(in: .whitespacesAndNewlines)
        working = "save"
        defer { working = nil }
        do {
            status = try await api.put("/canvas/credentials", CanvasSecrets.Body(baseUrl: url, token: token, validate: true))
            guard CanvasSecrets.save(baseURL: status?.baseUrl ?? url, token: token) else {
                error = "Connected, but the token couldn't be saved to the Keychain, so it won't be remembered after restart."
                return
            }
            tokenField = ""
            urlField = status?.baseUrl ?? url
            error = nil
            info = "Connected. Running the first sync…"
            await sync(syllabus: false)
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func sync(syllabus: Bool) async {
        guard let api else { return }
        working = "sync"
        defer { working = nil }
        do {
            let r: CanvasSyncRun = try await api.post(syllabus ? "/canvas/sync/syllabus" : "/canvas/sync", [String: String]())
            switch r.status {
            case "ok", "partial":
                var text = "Synced \(r.courses ?? 0) courses, \(r.assignments ?? 0) assignments, \(r.events ?? 0) events"
                if let s = r.syllabuses, s > 0 { text += ", \(s) syllabuses" }
                if let n = r.newAssignments, n > 0 { text += ". New assignments: \(n)" }
                if let ch = r.deadlineChanges, !ch.isEmpty { text += ". Deadlines changed: " + ch.map(\.name).joined(separator: ", ") }
                info = text + "."
                if r.status == "partial" { error = "Some items couldn't be read: \(r.error ?? "")" }
            case "already_running": info = r.message ?? "A sync is already running."
            default: error = r.error ?? r.message ?? "Sync failed."
            }
        } catch { self.error = error.localizedDescription }
        await refresh(live: false)
    }

    private func setInterval(_ minutes: Int) async {
        struct Body: Encodable { let syncMinutes: Int }
        do { status = try await api?.put("/canvas/settings", Body(syncMinutes: minutes)) }
        catch { self.error = error.localizedDescription }
    }

    private func setInSchedule(_ on: Bool) async {
        struct Body: Encodable { let inSchedule: Bool }
        do { status = try await api?.put("/canvas/settings", Body(inSchedule: on)) }
        catch { self.error = error.localizedDescription }
    }

    private func setMirror(_ on: Bool) async {
        struct Body: Encodable { let schoolMirror: Bool }
        do { status = try await api?.put("/canvas/settings", Body(schoolMirror: on)) }
        catch { self.error = error.localizedDescription }
    }

    private func remove(forget: Bool) async {
        do {
            let s: CanvasStatus? = try await api?.deleting("/canvas/credentials", query: ["forget_data": forget ? "true" : "false"])
            status = s
            KeychainStore.delete(.canvasCredentials)  // only after the backend removed them
        } catch { self.error = error.localizedDescription }
        tokenField = ""
        info = nil
        await refresh(live: false)
    }
}
