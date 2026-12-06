import SwiftUI

/// Settings → Canvas: school address + access token (Keychain), connection test, sync now, sync interval.
/// Read-only: proto_1 never submits, edits or messages anything in Canvas.
struct CanvasSettingsSection: View {
    @Environment(\.api) private var api
    @State private var status: CanvasStatus?
    @State private var urlField = ""
    @State private var tokenField = ""
    @State private var working: String?
    @State private var error: String?
    @State private var info: String?
    @State private var confirmRemove = false
    @State private var checked = false  // the first status check finished (ok or not)
    @State private var retry: (() -> Void)?

    private let intervals = [15, 30, 60, 120, 360, 1440]

    var body: some View {
        Section {
            LabeledContent("Status") {
                HStack(spacing: Space.sm) {
                    StatusDot(ok: status?.configured == true && status?.error == nil)
                    Text(statusText).lineLimit(3).multilineTextAlignment(.trailing).help(statusText)
                }
            }
            if let error { ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry) }
            if let info { Text(info).font(.captionText).foregroundStyle(.secondary) }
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
                // One row when it fits; in a narrow window Remove goes on its own line so nothing is cut off.
                ViewThatFits(in: .horizontal) {
                    HStack {
                        syncButtons
                        Spacer(minLength: Space.sm)
                        removeButton
                    }
                    VStack(alignment: .leading) {
                        HStack { syncButtons }
                        removeButton
                    }
                }
                Picker("Sync automatically every", selection: Binding(
                    get: { status?.syncMinutes ?? 30 },
                    set: { m in Task { await setInterval(m) } })) {
                    ForEach(intervals, id: \.self) { m in
                        Text(m < 60 ? "\(m) minutes" : m == 60 ? "hour" : m == 1440 ? "day" : "\(m / 60) hours").tag(m)
                    }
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
                        Text(Self.counts(courses: c.courses, assignments: c.assignments, events: c.events, syllabuses: c.syllabuses))
                            .foregroundStyle(.secondary).multilineTextAlignment(.trailing)
                    }
                }
            }
            Text("In Canvas: Account → Settings → Approved Integrations → + New Access Token. The token is saved in your Mac's Keychain and given only to proto_1's local backend. proto_1 only reads Canvas: it never submits work, changes grades or sends messages. Setup guide: docs/CANVAS_SETUP.md.")
                .font(.captionText).foregroundStyle(.secondary)
        } header: {
            Text("Canvas LMS")
        }
        .task {
            urlField = CanvasSecrets.load()?.baseUrl ?? ""
            await refresh(live: false)
            if urlField.isEmpty { urlField = status?.baseUrl ?? "" }
        }
        .confirmationDialog("Remove the Canvas connection?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove Token, Keep Synced Data") { Task { await remove(forget: false) } }
            Button("Remove Token and Synced Data", role: .destructive) { Task { await remove(forget: true) } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("The token is deleted from your Keychain. Nothing in Canvas changes. To fully revoke it, also delete it in Canvas → Account → Settings.")
        }
    }

    @ViewBuilder private var syncButtons: some View {
        Button(working == "sync" ? "Syncing…" : "Sync Now") { Task { await sync(syllabus: false) } }
            .disabled(working != nil || status?.syncing == true)
        Button("Refresh Syllabuses") { Task { await sync(syllabus: true) } }
            .disabled(working != nil || status?.syncing == true)
        Button("Test Connection") { Task { await refresh(live: true) } }
            .disabled(working != nil)
    }

    private var removeButton: some View {
        Button("Remove…", role: .destructive) { confirmRemove = true }
    }

    /// "3 courses · 1 assignment · …", with the right plural for each.
    static func counts(courses: Int, assignments: Int, events: Int, syllabuses: Int? = nil) -> String {
        var parts = [String(AttributedString(localized: "^[\(courses) course](inflect: true)").characters),
                     String(AttributedString(localized: "^[\(assignments) assignment](inflect: true)").characters),
                     String(AttributedString(localized: "^[\(events) event](inflect: true)").characters)]
        if let syllabuses {
            parts.append(syllabuses == 1 ? "1 syllabus" : "\(syllabuses) syllabuses")
        }
        return parts.joined(separator: " · ")
    }

    private var statusText: String {
        guard let s = status else { return checked ? "Couldn’t check" : "Checking…" }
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
        defer { checked = true }
        do {
            status = try await api?.get("/canvas/status", query: ["live": live ? "true" : "false"])
            if live, status?.error == nil { info = "Connection OK." }
        } catch {
            self.error = "Couldn’t check the Canvas connection. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await refresh(live: live) } }
        }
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
                error = "Connected, but the token couldn’t be saved to your Keychain, so it’ll be forgotten when proto_1 restarts. Unlock your login keychain, then click Save & Test again."
                return
            }
            tokenField = ""
            urlField = status?.baseUrl ?? url
            error = nil
            info = "Connected. Running the first sync…"
            await sync(syllabus: false)
        } catch {
            self.error = "Couldn’t connect to Canvas. Check the address and token, then click Save & Test again. (\(error.localizedDescription))"
            retry = nil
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
                var text = "Synced " + Self.counts(courses: r.courses ?? 0, assignments: r.assignments ?? 0, events: r.events ?? 0,
                                                   syllabuses: (r.syllabuses ?? 0) > 0 ? r.syllabuses : nil)
                if let n = r.newAssignments, n > 0 { text += ". New assignments: \(n)" }
                if let ch = r.deadlineChanges, !ch.isEmpty { text += ". Deadlines changed: " + ch.map(\.name).joined(separator: ", ") }
                info = text + "."
                if r.status == "partial" {
                    error = "Some Canvas items couldn’t be read. The rest synced; sync again later to pick them up. (\(r.error ?? "no details"))"
                    retry = { Task { await sync(syllabus: syllabus) } }
                }
            case "already_running": info = r.message ?? "A sync is already running."
            default:
                error = "Couldn’t sync Canvas. Try again in a moment. (\(r.error ?? r.message ?? "no details"))"
                retry = { Task { await sync(syllabus: syllabus) } }
            }
        } catch {
            self.error = "Couldn’t sync Canvas. Try again in a moment. (\(error.localizedDescription))"
            retry = { Task { await sync(syllabus: syllabus) } }
        }
        await refresh(live: false)
    }

    private func setInterval(_ minutes: Int) async {
        struct Body: Encodable { let syncMinutes: Int }
        do { status = try await api?.put("/canvas/settings", Body(syncMinutes: minutes)) }
        catch { report("Couldn’t change how often Canvas syncs.", error) }
    }

    private func setInSchedule(_ on: Bool) async {
        struct Body: Encodable { let inSchedule: Bool }
        do { status = try await api?.put("/canvas/settings", Body(inSchedule: on)) }
        catch { report("Couldn’t change whether Canvas events show in your schedule.", error) }
    }

    private func setMirror(_ on: Bool) async {
        struct Body: Encodable { let schoolMirror: Bool }
        do { status = try await api?.put("/canvas/settings", Body(schoolMirror: on)) }
        catch { report("Couldn’t change whether Canvas work is copied to the School page.", error) }
    }

    private func report(_ text: String, _ error: Error) {
        self.error = "\(text) Try again in a moment. (\(error.localizedDescription))"
        retry = nil
    }

    private func remove(forget: Bool) async {
        do {
            let s: CanvasStatus? = try await api?.deleting("/canvas/credentials", query: ["forget_data": forget ? "true" : "false"])
            status = s
            KeychainStore.delete(.canvasCredentials)  // only after the backend removed them
        } catch { report("Couldn’t remove the Canvas connection.", error) }
        tokenField = ""
        info = nil
        await refresh(live: false)
    }
}
