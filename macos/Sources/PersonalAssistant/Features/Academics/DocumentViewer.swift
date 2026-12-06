import AppKit
import PDFKit
import SwiftUI

/// Opens a study document inside the app: PDFs in a PDF viewer, everything else as readable text.
/// "Open in Preview" and "Save a Copy…" work on the stored original when there is one.
struct DocumentViewer: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let document: AcadDocument

    @State private var pdf: PDFDocument?
    @State private var fileData: Data?
    @State private var text: String?
    @State private var error: String?        // opening failed
    @State private var actionError: String?  // Open in Preview / Save a Copy failed
    @State private var loading = true

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: Space.md) {
                Image(systemName: document.isPDF ? "doc.richtext" : "doc.text").foregroundStyle(.secondary)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(document.title).font(.sectionTitle).lineLimit(1).help(document.title)
                    Text([document.course, document.category.replacingOccurrences(of: "_", with: " ").capitalized,
                          document.pages.map { "\($0) pages" }].compactMap { $0 }.joined(separator: " · "))
                        .font(.captionText).foregroundStyle(.secondary)
                }
                Spacer()
                if fileData != nil {
                    IconButton(icon: "arrow.up.forward.app", help: "Open in Preview") { openInPreview() }
                    IconButton(icon: "square.and.arrow.down", help: "Save a Copy…") { saveCopy() }
                }
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            .padding(Space.md)
            if let actionError {
                ErrorBanner(message: actionError, onDismiss: { self.actionError = nil })
                    .padding(.horizontal, Space.md).padding(.bottom, Space.md)
            }
            Divider()
            Group {
                if loading {
                    LoadingState(text: "Opening…").frame(maxHeight: .infinity)
                } else if let pdf {
                    PDFKitView(document: pdf)
                } else if let text, !text.isEmpty {
                    ScrollView {
                        MarkdownView(text: text).padding(Space.xl).frame(maxWidth: Layout.readingWidth, alignment: .leading)
                            .frame(maxWidth: .infinity)
                    }
                } else if let error {
                    EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t open this document",
                               message: error, actionTitle: "Try Again") { Task { await load() } }
                        .frame(maxHeight: .infinity)
                } else {
                    EmptyState(icon: "doc.questionmark", title: "Nothing to show yet",
                               message: "There’s no readable text in this document yet. If it was just added, it may still be processing.")
                        .frame(maxHeight: .infinity)
                }
            }
        }
        .frame(minWidth: 720, idealWidth: 860, minHeight: 560, idealHeight: 760)
        .task { await load() }
    }

    private func load() async {
        guard let api else { return }
        loading = true
        error = nil
        defer { loading = false }
        if document.hasFile == true {
            if let data = try? await api.data("/academic/documents/\(document.id)/file") {
                fileData = data
                if document.isPDF, let p = PDFDocument(data: data) { pdf = p; return }
            }
        }
        do {
            let t: AcadDocumentText = try await api.get("/academic/documents/\(document.id)/text")
            text = t.text
        } catch {
            self.error = "Check that proto_1’s backend is running, then try again. (\(error.localizedDescription))"
        }
    }

    private func tempURL() throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appending(path: "proto_1-documents", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appending(path: document.filename.isEmpty ? "document" : document.filename)
    }

    private func openInPreview() {
        guard let fileData else { return }
        do {
            let url = try tempURL()
            try fileData.write(to: url, options: .atomic)
            NSWorkspace.shared.open(url)
            actionError = nil
        } catch {
            actionError = "Couldn’t open “\(document.title)” in Preview. Try Save a Copy… instead. (\(error.localizedDescription))"
        }
    }

    private func saveCopy() {
        guard let fileData else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = document.filename
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try fileData.write(to: url, options: .atomic)
            actionError = nil
        } catch {
            actionError = "Couldn’t save a copy there. Choose another folder and try again. (\(error.localizedDescription))"
        }
    }
}

private struct PDFKitView: NSViewRepresentable {
    let document: PDFDocument

    func makeNSView(context: Context) -> PDFView {
        let v = PDFView()
        v.document = document
        v.autoScales = true
        v.displayMode = .singlePageContinuous
        v.backgroundColor = NSColor(Theme.background)
        return v
    }

    func updateNSView(_ v: PDFView, context: Context) {
        if v.document !== document { v.document = document }
    }
}
