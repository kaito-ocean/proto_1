import AppKit
import SwiftUI

/// Settings → Programs: the only programs the assistant may start (you confirm each run; never others).
struct ProgramsSettingsSection: View {
    @Environment(\.api) private var api

    @State private var programs: [ApprovedProgram] = []
    @State private var adding = false
    @State private var error: String?
    @State private var removing: ApprovedProgram?

    var body: some View {
        Section {
            if programs.isEmpty {
                Text("No programs yet.").foregroundStyle(.secondary)
            }
            ForEach(programs) { p in
                HStack {
                    Image(nsImage: NSWorkspace.shared.icon(forFile: p.path)).resizable().frame(width: 20, height: 20)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(p.name)
                        Text(([p.path] + p.args).joined(separator: " ")).font(.caption).foregroundStyle(.secondary)
                            .lineLimit(1).truncationMode(.middle)
                    }
                    Spacer()
                    Button(role: .destructive) { removing = p } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.borderless).help("Remove").accessibilityLabel("Remove \(p.name)")
                }
            }
            Button("Add Program…") { adding = true }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        } header: {
            Text("Programs")
        } footer: {
            Text("Ask the assistant (here or in your private Telegram chat) to “open Spotify” or “run backup”. It can only start programs on this list, with the exact arguments saved here, and you confirm every run. Nobody else can see or run them, and they never run from group chats.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .task { await load() }
        .confirmDelete($removing, title: { "Remove “\($0.name)” from approved programs?" },
                       message: "The assistant won't be able to start it any more. The program itself isn't touched.") { p in
            Task { await remove(p) }
        }
        .sheet(isPresented: $adding) { AddProgramSheet { await load() } }
    }

    private func load() async {
        programs = (try? await api?.get("/programs")) ?? []
    }

    private func remove(_ p: ApprovedProgram) async {
        do { try await api?.delete("/programs/\(p.id)"); await load() } catch { self.error = error.localizedDescription }
    }
}

private struct AddProgramSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    var onAdded: () async -> Void

    @State private var path = ""
    @State private var name = ""
    @State private var args = ""
    @State private var description = ""
    @State private var error: String?

    var body: some View {
        Form {
            Section("Approve a program") {
                HStack {
                    Text(path.isEmpty ? "No program chosen" : path).lineLimit(1).truncationMode(.middle)
                        .foregroundStyle(path.isEmpty ? .secondary : .primary)
                    Spacer()
                    Button("Choose…") { choose() }
                }
                TextField("Name", text: $name, prompt: Text("What you'll call it, e.g. Spotify"))
                TextField("Arguments", text: $args, prompt: Text("Optional, separated by spaces"))
                TextField("Description", text: $description, prompt: Text("Optional: what it does"))
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: 480, height: 330)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Add") { Task { await save() } }.disabled(path.isEmpty || name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.treatsFilePackagesAsDirectories = false
        panel.directoryURL = URL(filePath: "/Applications")
        panel.message = "Choose an app or a script the assistant may start"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        path = url.path
        if name.isEmpty { name = url.deletingPathExtension().lastPathComponent }
    }

    private func save() async {
        guard let api else { return }
        struct Body: Encodable { let name: String; let path: String; let args: [String]; let description: String? }
        let body = Body(name: name.trimmingCharacters(in: .whitespaces), path: path,
                        args: args.split(separator: " ").map(String.init),
                        description: description.isEmpty ? nil : description)
        do {
            let _: ApprovedProgram = try await api.post("/programs", body)
            await onAdded()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
