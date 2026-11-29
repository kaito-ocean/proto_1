import SwiftUI

/// Rounded card with a subtle border — the basic building block of the dashboard.
struct Card<Content: View>: View {
    var title: String?
    var icon: String?
    var fillHeight = false  // stretch to the row's height (e.g. a row of equal stat cards)
    var actionTitle: String? = nil  // a small button at the right of the title, e.g. "Open"
    var action: (() -> Void)? = nil
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if title != nil || actionTitle != nil {
                HStack(alignment: .firstTextBaseline) {
                    if let title {
                        Label {
                            Text(title).font(.headline)
                        } icon: {
                            if let icon { Image(systemName: icon).foregroundStyle(.secondary) }
                        }
                    }
                    Spacer(minLength: 8)
                    if let actionTitle, let action {
                        Button(action: action) {
                            HStack(spacing: 2) {
                                Text(actionTitle)
                                Image(systemName: "chevron.right").font(.caption2.weight(.semibold))
                            }
                            .font(.callout)
                        }
                        .buttonStyle(.borderless)
                        .foregroundStyle(Color.accentColor)
                    }
                }
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: fillHeight ? .infinity : nil, alignment: .topLeading)
        .background(Theme.background, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Theme.line))
    }
}

struct PriorityBadge: View {
    let priority: Priority

    var color: Color {
        switch priority {
        case .low: .gray
        case .medium: .blue
        case .high: .orange
        case .urgent: .red
        }
    }

    var body: some View {
        Text(priority.label)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 6).padding(.vertical, 2)
            .foregroundStyle(color)
            .background(color.opacity(0.14), in: Capsule())
    }
}

struct StatusDot: View {
    let ok: Bool
    var body: some View {
        Circle().fill(ok ? Color.green : Color.red).frame(width: 8, height: 8)
    }
}

/// Small inline error banner with an optional dismiss.
struct ErrorBanner: View {
    let message: String
    var onDismiss: (() -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.circle.fill").foregroundStyle(.orange)
            Text(message).font(.callout).textSelection(.enabled)
            Spacer()
            if let onDismiss {
                Button { onDismiss() } label: { Image(systemName: "xmark") }.buttonStyle(.borderless)
            }
        }
        .padding(10)
        .background(.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
    }
}

extension Date {
    /// "Today 3:00 PM", "Tomorrow 9:00 AM", "Mon, Dec 1"…
    var relativeDue: String {
        let cal = AppTime.calendar
        let time = AppTime.time(self)
        if cal.isDateInToday(self) { return "Today \(time)" }
        if cal.isDateInTomorrow(self) { return "Tomorrow \(time)" }
        if cal.isDateInYesterday(self) { return "Yesterday \(time)" }
        let sameYear = cal.component(.year, from: self) == cal.component(.year, from: .now)
        return AppTime.date(self, year: !sameYear, weekday: sameYear)
    }
}

/// Height of the bars along the bottom of the window (sidebar, chat list, message box).
/// Shared so their divider lines sit at exactly the same height.
enum BottomBar {
    static let height: CGFloat = 56
}

/// A row pinned to the bottom of a sidebar-style list (Settings in the main sidebar, New chat in the
/// chat list). Looks like a list row and highlights when its screen is showing.
struct BottomBarButton: View {
    let title: String
    let icon: String
    var selected = false
    var shortcut: KeyboardShortcut?
    var help: String?
    var action: () -> Void
    @State private var hovering = false

    var body: some View {
        VStack(spacing: 0) {
            ThemeLine()
            Button(action: action) {
                Label(title, systemImage: icon)
                    .foregroundStyle(selected ? Color.white : Color.primary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 8).padding(.vertical, 6)
                    .background(selected ? Color.accentColor : hovering ? Color.primary.opacity(0.08) : .clear,
                                in: RoundedRectangle(cornerRadius: 6))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .keyboardShortcut(shortcut)
            .help(help ?? title)
            .padding(.horizontal, 10)
            .frame(height: BottomBar.height - 1)  // minus the divider
        }
        .background(Theme.background)
    }
}

extension View {
    /// Opaque toolbar in the same colour as the page: content scrolling underneath is hidden,
    /// and there's no visible band between the toolbar and the page.
    func solidToolbar() -> some View {
        self
            .toolbarBackground(Theme.background, for: .windowToolbar)
            .toolbarBackground(.visible, for: .windowToolbar)
    }
}

extension EnvironmentValues {
    @Entry var editorTitleHidden = false
}

private struct SheetTitle: ViewModifier {
    let title: String
    @Environment(\.editorTitleHidden) private var hidden
    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .top, spacing: 0) {
            if !hidden {
                Text(title).font(.title3.weight(.semibold))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 20).padding(.top, 18).padding(.bottom, 2)
            }
        }
    }
}

extension View {
    /// Title at the top of an editor sheet ("New Habit", "Edit Task"…).
    func sheetTitle(_ title: String) -> some View { modifier(SheetTitle(title: title)) }
}

/// Search box that lives in the page (not the window's top bar).
struct SearchField: View {
    let prompt: String
    @Binding var text: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            TextField(prompt, text: $text, prompt: Text(prompt)).textFieldStyle(.plain).labelsHidden()
            if !text.isEmpty {
                Button { text = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                    .buttonStyle(.plain).help("Clear")
            }
        }
        .padding(.horizontal, 8).padding(.vertical, 5)
        .background(Theme.background, in: RoundedRectangle(cornerRadius: 7))
        .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Theme.line))
    }
}


// MARK: - Shared patterns (used on every screen so they behave the same)

extension View {
    /// Ask before deleting. `item` non-nil shows the dialog; the title names the thing being deleted.
    func confirmDelete<T>(_ item: Binding<T?>, title: @escaping (T) -> String,
                          message: String = "This can't be undone.", perform: @escaping (T) -> Void) -> some View {
        confirmationDialog(item.wrappedValue.map(title) ?? "Delete?",
                           isPresented: Binding(get: { item.wrappedValue != nil }, set: { if !$0 { item.wrappedValue = nil } }),
                           titleVisibility: .visible, presenting: item.wrappedValue) { value in
            Button("Delete", role: .destructive) { perform(value) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in Text(message) }
    }
}

/// Empty state used inside lists and pages: an icon, one sentence and an optional action.
struct EmptyState: View {
    let icon: String
    let title: String
    var message: String? = nil
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: icon).font(.system(size: 28)).foregroundStyle(.tertiary)
            Text(title).font(.headline)
            if let message { Text(message).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 380) }
            if let actionTitle, let action { Button(actionTitle, action: action).padding(.top, 4) }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 28)
    }
}

/// Spacing and shapes shared by every screen.
enum Layout {
    static let page: CGFloat = 24        // padding around a page's content
    static let gap: CGFloat = 16         // between cards
    static let radius: CGFloat = 12      // cards and panels
    static let smallRadius: CGFloat = 8  // banners, inputs, chips
}


/// The app's switch: label on the left, switch at the far right edge (same as Settings rows), everywhere.
struct TrailingSwitchStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 8) {
            configuration.label
            Spacer(minLength: 8)
            Toggle("", isOn: configuration.$isOn).labelsHidden().toggleStyle(.switch)
        }
    }
}

extension ToggleStyle where Self == TrailingSwitchStyle {
    static var trailingSwitch: TrailingSwitchStyle { TrailingSwitchStyle() }
}
