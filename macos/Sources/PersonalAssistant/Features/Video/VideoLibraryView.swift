import AppKit
import SwiftUI

/// Entertainment → Video: the watch-later library. Videos arrive from the chat or Telegram ("Save this video for
/// later: <link>") or the Add Video button; the local AI sorts them into topics. Clicking a video opens the original
/// link in the browser.
struct VideoLibraryView: View {
    enum Show: String, CaseIterable, Identifiable {
        case all = "All", unwatched = "Unwatched", watched = "Watched"
        var id: String { rawValue }
    }

    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var videos: [SavedVideo] = []
    @State private var topics: [VideoTopic] = []
    @State private var search = ""
    @AppStorage("videoShow") private var show: Show = .all
    @State private var topicId: Int?
    @State private var subtopicId: Int?
    @State private var loaded = false
    @State private var adding = false
    @State private var managing = false
    @State private var recategorizing: SavedVideo?
    @State private var removing: SavedVideo?
    @State private var message: String?
    @State private var error: String?
    @State private var retry: (() -> Void)?

    private var filtering: Bool { !search.isEmpty || topicId != nil || show == .watched }
    private var selectedTopic: VideoTopic? { topics.first { $0.id == topicId } }

    var body: some View {
        VStack(spacing: 0) {
            PageActions {
                SearchField(prompt: "Search videos", text: $search).frame(maxWidth: 240)
                PageTabs(selection: $show, tabs: Show.allCases, label: "Show")
            } trailing: {
                IconButton(icon: "folder.badge.gearshape", help: "Manage topics") { managing = true }
                Button { adding = true } label: { Label("Add Video", systemImage: "plus") }.primaryAction()
            }
            .pageWidth()
            PageScroll {
                if loaded, let error {
                    ErrorBanner(message: error, onDismiss: { self.error = nil; retry = nil }, onRetry: retry)
                }
                if let message { Banner(message: message, icon: "checkmark.circle.fill", color: Theme.success) { self.message = nil } }
                if !loaded {
                    if let error {
                        EmptyState(icon: "exclamationmark.triangle", title: "Couldn’t load your videos",
                                   message: error, actionTitle: "Try Again") { Task { await load() } }
                            .cardBackground()
                    } else {
                        LoadingState(text: "Loading videos…")
                    }
                } else if videos.isEmpty && !filtering && show == .all {
                    EmptyState(icon: "play.rectangle", title: "No videos yet",
                               message: "In the AI Assistant chat (or Telegram) say “Save this video for later:” with a YouTube link, or add one here. The AI sorts each video into a topic.",
                               actionTitle: "Add Video") { adding = true }
                        .cardBackground()
                } else {
                    topicBar
                    if !filtering, show != .watched, videos.count > 4 {
                        let recent = Array(videos.filter { !$0.watched }.prefix(6))
                        if !recent.isEmpty {
                            SectionHeader("Recently added")
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: Layout.gap) {
                                    ForEach(recent) { v in card(v).frame(width: 260) }
                                }
                                .padding(.vertical, Space.xxs)
                            }
                        }
                    }
                    SectionHeader(heading, subtitle: String(AttributedString(localized: "^[\(videos.count) video](inflect: true)").characters))
                    if videos.isEmpty {
                        noMatches.cardBackground()
                    } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 240), spacing: Layout.gap, alignment: .top)],
                                  alignment: .leading, spacing: Layout.gap) {
                            ForEach(videos) { v in card(v) }
                        }
                    }
                }
            }
        }
        .navigationTitle("Video")
        .task(id: "\(search)|\(show)|\(topicId ?? 0)|\(subtopicId ?? 0)|\(events.dataVersion)") {
            try? await Task.sleep(for: .milliseconds(search.isEmpty ? 0 : 250))
            await load()
        }
        .sheet(isPresented: $adding) {
            AddVideoSheet { r in
                message = r.message
                events.dataChanged()
            }
        }
        .sheet(item: $recategorizing) { v in ChangeTopicSheet(video: v, topics: topics) { events.dataChanged() } }
        .sheet(isPresented: $managing) { ManageTopicsSheet(topics: topics) { events.dataChanged() } }
        .confirmDelete($removing, title: { "Remove “\($0.title)” from your library?" },
                       message: "Only the saved entry is removed; the video on YouTube isn’t affected.",
                       action: "Remove") { v in
            Task { await remove(v) }
        }
    }

    /// The filters left nothing: say why, and offer the way back to every video.
    @ViewBuilder private var noMatches: some View {
        if !search.isEmpty {
            EmptyState(icon: "magnifyingglass", title: "No videos match “\(search)”",
                       message: "Titles and channels are searched.", actionTitle: "Clear Search") { search = "" }
        } else if show == .unwatched && topicId == nil {
            EmptyState(icon: "checkmark.circle", title: "Nothing left to watch",
                       message: "Every saved video is marked as watched.", actionTitle: "Show All") { show = .all }
        } else {
            EmptyState(icon: "line.3.horizontal.decrease.circle", title: "No videos match these filters",
                       actionTitle: "Clear Filters") { topicId = nil; subtopicId = nil; show = .all }
        }
    }

    private var heading: String {
        if let s = selectedTopic?.subtopics.first(where: { $0.id == subtopicId }) { return "\(selectedTopic!.name) → \(s.name)" }
        if let t = selectedTopic { return t.name }
        return search.isEmpty ? "All videos" : "Search results"
    }

    // MARK: Topic filter

    private var topicBar: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            // Wraps instead of scrolling sideways, so no topic is hidden past the edge.
            FlowLayout(spacing: Space.xs) {
                chip("All", count: nil, selected: topicId == nil) { topicId = nil; subtopicId = nil }
                ForEach(topics.filter { $0.count > 0 }) { t in
                    chip(t.name, count: t.count, selected: topicId == t.id) {
                        topicId = topicId == t.id ? nil : t.id
                        subtopicId = nil
                    }
                }
            }
            if let t = selectedTopic, !t.subtopics.filter({ $0.count > 0 }).isEmpty {
                FlowLayout(spacing: Space.xs) {
                    chip("All \(t.name)", count: nil, selected: subtopicId == nil, small: true) { subtopicId = nil }
                    ForEach(t.subtopics.filter { $0.count > 0 }) { s in
                        chip(s.name, count: s.count, selected: subtopicId == s.id, small: true) {
                            subtopicId = subtopicId == s.id ? nil : s.id
                        }
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Topics")
    }

    private func chip(_ title: String, count: Int?, selected: Bool, small: Bool = false,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: Space.xs) {
                Text(title)
                if let count { Text("\(count)").monospacedDigit().foregroundStyle(selected ? Theme.onAccent : Theme.textMuted) }
            }
            .font(small ? .captionText : .secondaryText)
            .lineLimit(1)
            .padding(.horizontal, small ? Space.sm : Space.md).padding(.vertical, small ? Space.xxs : Space.xs)
            .foregroundStyle(selected ? Theme.onAccent : Theme.textPrimary)
            .background(selected ? Theme.accent : Theme.surfaceSecondary, in: Capsule())
            .overlay(Capsule().strokeBorder(selected ? .clear : Theme.border))
            .contentShape(Capsule())
        }
        .buttonStyle(.press)
        .accessibilityLabel(count.map { String(AttributedString(localized: "\(title), ^[\($0) video](inflect: true)").characters) } ?? title)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    // MARK: Cards

    private func card(_ v: SavedVideo) -> some View {
        VideoCard(video: v, open: { open(v) }, toggleWatched: { Task { await setWatched(v, !v.watched) } })
            .accessibilityAction(named: v.watched ? "Mark as Unwatched" : "Mark as Watched") { Task { await setWatched(v, !v.watched) } }
            .accessibilityAction(named: "Change Topic") { recategorizing = v }
            .accessibilityAction(named: "Remove from Library") { removing = v }
            .contextMenu {
                Button("Open in Browser") { open(v) }
                Button(v.watched ? "Mark as Unwatched" : "Mark as Watched") { Task { await setWatched(v, !v.watched) } }
                Button("Change Topic…") { recategorizing = v }
                Button("Sort with AI") { Task { await classify(v) } }
                Button("Refresh Details") { Task { await refresh(v) } }
                Button("Copy Link") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(v.url, forType: .string)
                }
                Divider()
                Button("Remove from Library…", role: .destructive) { removing = v }
            }
    }

    // MARK: Actions

    private func open(_ v: SavedVideo) {
        if let u = URL(string: v.url) { NSWorkspace.shared.open(u) }
    }

    private func load() async {
        guard let api else { return }
        var q: [String: String?] = ["q": search]
        if show != .all { q["watched"] = show == .watched ? "true" : "false" }
        if let s = subtopicId { q["category_id"] = String(s) } else if let t = topicId { q["topic_id"] = String(t) }
        do {
            async let v: [SavedVideo] = api.get("/videos", query: q)
            async let c: [VideoTopic] = api.get("/videos/categories")
            (videos, topics) = try await (v, c)
            if let t = topicId, !topics.contains(where: { $0.id == t }) { topicId = nil; subtopicId = nil }
            if !loaded || retry != nil { error = nil; retry = nil }
            loaded = true
        } catch is CancellationError {
        } catch {
            fail(loaded ? "Couldn’t refresh your videos. Try again in a moment." : "Check that proto_1’s backend is running, then try again.",
                 error) { Task { await load() } }
        }
    }

    /// Shows what failed and what to do next, with the system detail in brackets and a Try Again.
    private func fail(_ what: String, _ error: Error, retry: @escaping () -> Void) {
        self.error = "\(what) (\(error.localizedDescription))"
        self.retry = retry
    }

    private func setWatched(_ v: SavedVideo, _ on: Bool) async {
        do {
            let _: SavedVideo = try await api!.patch("/videos/\(v.id)", ["watched": on])
            events.dataChanged()
        } catch {
            fail("Couldn’t mark “\(v.title)” as \(on ? "watched" : "unwatched"). Try again in a moment.", error) {
                Task { await setWatched(v, on) }
            }
        }
    }

    private func classify(_ v: SavedVideo) async {
        struct Out: Decodable { let label: String }
        do {
            let o: Out = try await api!.post("/videos/\(v.id)/classify", [String: String]())
            message = "“\(v.title)” is now in \(o.label)."
            events.dataChanged()
        } catch {
            fail("Couldn’t sort “\(v.title)” with AI. Check that the local AI model is running, then try again.", error) {
                Task { await classify(v) }
            }
        }
    }

    private func refresh(_ v: SavedVideo) async {
        do {
            let r: SavedVideo = try await api!.post("/videos/\(v.id)/refresh", [String: String]())
            VideoThumbnail.forget(v.id)
            message = r.metadataStatus == "ok" ? "Updated “\(r.title)”." : "YouTube still doesn’t return this video’s details."
            events.dataChanged()
        } catch {
            fail("Couldn’t refresh the details of “\(v.title)”. Try again in a moment.", error) { Task { await refresh(v) } }
        }
    }

    private func remove(_ v: SavedVideo) async {
        do {
            try await api?.delete("/videos/\(v.id)")
            events.dataChanged()
        } catch {
            fail("Couldn’t remove “\(v.title)”. Try again in a moment.", error) { Task { await remove(v) } }
        }
    }
}

// MARK: - Card

private struct VideoCard: View {
    let video: SavedVideo
    var open: () -> Void
    var toggleWatched: () -> Void
    @State private var hovering = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ZStack(alignment: .topTrailing) {
                VideoThumbnail(video: video)
                    .opacity(video.watched ? 0.5 : 1)
                if video.watched {
                    StatusBadge(text: "Watched", color: Theme.success, icon: "checkmark")
                        .background(Theme.surface.opacity(0.8), in: Capsule())
                        .padding(Space.sm)
                }
                if hovering {  // a pointer cue only; the card itself says what it does to VoiceOver
                    Image(systemName: "play.fill")
                        .font(.system(size: IconSize.large, weight: .semibold)).foregroundStyle(Theme.onAccent)
                        .frame(width: Space.xxl + Space.lg, height: Space.xxl + Space.lg)
                        .background(Theme.accent, in: Circle())
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .accessibilityHidden(true)
                }
            }
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(video.title).font(.rowTitle).lineLimit(2, reservesSpace: true).multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .topLeading)
                StatusBadge(text: video.topicLabel, color: Theme.accent)
                HStack(spacing: Space.xs) {
                    Text(details)
                        .font(.captionText).foregroundStyle(Theme.textSecondary).lineLimit(1)
                    Spacer(minLength: 0)
                    IconButton(icon: video.watched ? "arrow.uturn.backward.circle" : "checkmark.circle",
                               help: video.watched ? "Mark as unwatched" : "Mark as watched", action: toggleWatched)
                }
            }
            .padding(Space.md)
        }
        .clipShape(RoundedRectangle(cornerRadius: Layout.radius, style: .continuous))
        .cardBackground()
        .pressable(spoken, action: open)
        .onHover { hovering = $0 }
        .help(video.title)
    }

    private var details: String { [video.channel, AppTime.date(video.addedAt)].compactMap { $0 }.joined(separator: " · ") }

    /// What VoiceOver reads for the whole card (the watched button is offered as an action on it).
    private var spoken: String {
        [video.title, video.topicLabel, details, video.watched ? "Watched" : nil, "Opens in your browser"]
            .compactMap { $0 }.joined(separator: ", ")
    }
}

/// The local thumbnail copy, fetched through the backend; a placeholder when there isn't one.
struct VideoThumbnail: View {
    @Environment(\.api) private var api
    let video: SavedVideo
    @State private var image: NSImage?

    nonisolated(unsafe) private static let cache = NSCache<NSNumber, NSImage>()
    static func forget(_ id: Int) { cache.removeObject(forKey: NSNumber(value: id)) }

    var body: some View {
        // A fixed 16:9 frame that the picture always fills (cropped, never letterboxed).
        Rectangle().fill(Theme.surfaceSecondary)
            .aspectRatio(16 / 9, contentMode: .fit)
            .overlay {
                if let image {
                    Image(nsImage: image).resizable().scaledToFill()
                } else {
                    Image(systemName: video.metadataStatus == "ok" ? "play.rectangle" : "eye.slash")
                        .font(.system(size: IconSize.empty, weight: .light)).foregroundStyle(Theme.textMuted)
                }
            }
            .clipped()
        .task(id: "\(video.id)|\(video.hasThumbnail)|\(video.title)") {
            if let hit = Self.cache.object(forKey: NSNumber(value: video.id)) { image = hit; return }
            guard video.hasThumbnail, let api, let data = try? await api.data("/videos/\(video.id)/thumbnail"),
                  let img = NSImage(data: data) else { return }
            Self.cache.setObject(img, forKey: NSNumber(value: video.id))
            image = img
        }
    }
}

// MARK: - Sheets

private struct AddVideoSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    var saved: (SaveVideoResult) -> Void
    @State private var url = ""
    @State private var saving = false
    @State private var error: String?

    var body: some View {
        Form {
            TextField("YouTube link", text: $url, prompt: Text("https://www.youtube.com/watch?v=…"))
                .onSubmit { if canSave { Task { await save() } } }
            Text("The title, channel and thumbnail are read from YouTube, and the AI picks a topic (you can change it).")
                .font(.captionText).foregroundStyle(Theme.textSecondary)
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle("Add Video")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button { Task { await save() } } label: { LoadingLabel(title: "Save", loading: saving) }
                    .disabled(!canSave)
            }
        }
        .onAppear {  // paste a YouTube link from the clipboard if there is one
            if let s = NSPasteboard.general.string(forType: .string), s.contains("youtu") { url = s }
        }
    }

    private var canSave: Bool { !saving && url.trimmingCharacters(in: .whitespaces).count >= 8 }

    private func save() async {
        guard let api else { return }
        saving = true
        defer { saving = false }
        struct Body: Encodable { let url: String }
        do {
            let r: SaveVideoResult = try await api.post("/videos", Body(url: url.trimmingCharacters(in: .whitespaces)))
            saved(r)
            dismiss()
        } catch {
            self.error = "Couldn’t save this video. Check that the link is a YouTube video, then try again. (\(error.localizedDescription))"
        }
    }
}

private struct ChangeTopicSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    let video: SavedVideo
    let topics: [VideoTopic]
    var changed: () -> Void
    @State private var topic = ""
    @State private var subtopic = ""
    @State private var error: String?

    private var subs: [VideoSubtopic] { topics.first { $0.name.lowercased() == topic.lowercased() }?.subtopics ?? [] }

    var body: some View {
        Form {
            LabeledContent("Video", value: video.title)
            Picker("Topic", selection: $topic) {
                ForEach(topics) { Text($0.name).tag($0.name) }
                if !topics.contains(where: { $0.name == topic }) && !topic.isEmpty { Text(topic).tag(topic) }
            }
            TextField("Or a new topic", text: $topic, prompt: Text("Type a new topic name"))
            TextField("Subtopic (optional)", text: $subtopic, prompt: Text(subs.isEmpty ? "e.g. Roman Empire" : subs.map(\.name).prefix(3).joined(separator: ", ")))
            if !subs.isEmpty {
                LabeledContent("Existing subtopics") {
                    FlowLayout(spacing: Space.xs) {
                        ForEach(subs.prefix(6)) { s in
                            Button(s.name) { subtopic = s.name }.secondaryAction().controlSize(.small)
                        }
                    }
                }
            }
            if let error { ErrorBanner(message: error) }
        }
        .formStyle(.grouped)
        .frame(width: SheetWidth.form)
        .sheetTitle("Change Topic")
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { Task { await save() } }.disabled(topic.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .onAppear { topic = video.topic; subtopic = video.subtopic ?? "" }
    }

    private func save() async {
        struct Body: Encodable { let topic: String; let subtopic: String? }
        do {
            let s = subtopic.trimmingCharacters(in: .whitespaces)
            let _: SavedVideo = try await api!.patch("/videos/\(video.id)", Body(topic: topic.trimmingCharacters(in: .whitespaces),
                                                                                 subtopic: s.isEmpty ? nil : s))
            changed()
            dismiss()
        } catch {
            self.error = "Couldn’t change the topic. Try again in a moment. (\(error.localizedDescription))"
        }
    }
}

private struct ManageTopicsSheet: View {
    @Environment(\.api) private var api
    @Environment(\.dismiss) private var dismiss
    @State var topics: [VideoTopic]
    var changed: () -> Void
    @State private var renaming: (id: Int, name: String)?
    @State private var newName = ""
    @State private var deleting: VideoTopic?
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            List {
                if topics.isEmpty {
                    EmptyState(icon: "folder", title: "No topics yet",
                               message: "The AI creates topics as it sorts your videos.")
                        .listRowSeparator(.hidden)
                }
                ForEach(topics) { t in
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        HStack {
                            Text(t.name).font(.rowTitle)
                            Text("^[\(t.count) video](inflect: true)").font(.captionText).foregroundStyle(Theme.textSecondary)
                            if t.createdBy == "ai" { StatusBadge(text: "Added by AI", color: Theme.ai) }
                            Spacer()
                            if t.name != "Other" {
                                IconButton(icon: "pencil", help: "Rename “\(t.name)”") { renaming = (t.id, t.name); newName = t.name }
                                Menu {
                                    ForEach(topics.filter { $0.id != t.id }) { o in
                                        Button(o.name) { Task { await merge(t.id, into: o.id) } }
                                    }
                                } label: { Image(systemName: "arrow.triangle.merge") }
                                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                                .help("Merge “\(t.name)” into another topic").accessibilityLabel("Merge “\(t.name)” into another topic")
                                IconButton(icon: "trash", help: "Delete “\(t.name)”", role: .destructive) { deleting = t }
                            }
                        }
                        if !t.subtopics.isEmpty {
                            Text(t.subtopics.map { "\($0.name) (\($0.count))" }.joined(separator: " · "))
                                .font(.captionText).foregroundStyle(Theme.textSecondary)
                        }
                    }
                    .padding(.vertical, Space.xxs)
                }
            }
            .themedScroll()
            if let r = renaming {
                HStack(spacing: Space.sm) {
                    TextField("New name", text: $newName).textFieldStyle(.roundedBorder)
                        .onSubmit { if !trimmedName.isEmpty { Task { await rename(r.id) } } }
                    Button("Cancel") { renaming = nil }
                    Button("Rename") { Task { await rename(r.id) } }.primaryAction().disabled(trimmedName.isEmpty)
                }
                .padding(Space.md)
            }
            if let error { ErrorBanner(message: error) { self.error = nil }.padding(Space.md) }
        }
        .frame(width: SheetWidth.wide, height: 520)
        .sheetTitle("Topics")
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        .confirmDelete($deleting, title: { "Delete the topic “\($0.name)”?" },
                       message: "Its videos move to Other; nothing is removed from your library.") { t in
            Task { await delete(t) }
        }
    }

    private var trimmedName: String { newName.trimmingCharacters(in: .whitespaces) }

    private func reload() async {
        topics = (try? await api?.get("/videos/categories")) ?? topics
        changed()
    }

    private func rename(_ id: Int) async {
        struct Body: Encodable { let name: String }
        do {
            struct Out: Decodable { let id: Int }
            let _: Out = try await api!.patch("/videos/categories/\(id)", Body(name: trimmedName))
            renaming = nil
            error = nil
            await reload()
        } catch { self.error = "Couldn’t rename this topic. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func merge(_ id: Int, into target: Int) async {
        struct Body: Encodable { let mergeInto: Int }
        struct Out: Decodable { let mergedInto: Int }
        do {
            let _: Out = try await api!.patch("/videos/categories/\(id)", Body(mergeInto: target))
            error = nil
            await reload()
        } catch { self.error = "Couldn’t merge these topics. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func delete(_ t: VideoTopic) async {
        do {
            try await api?.delete("/videos/categories/\(t.id)")
            error = nil
            await reload()
        } catch { self.error = "Couldn’t delete “\(t.name)”. Try again in a moment. (\(error.localizedDescription))" }
    }
}
