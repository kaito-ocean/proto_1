import SwiftUI

// The design system's shared building blocks. Screens use these instead of styling things themselves.
// Documentation: docs/DESIGN_SYSTEM.md. Colours live in Theme.swift.

// MARK: - Tokens

/// Spacing scale (points). Use these instead of arbitrary numbers.
enum Space {
    static let xxs: CGFloat = 2
    static let xs: CGFloat = 4
    static let sm: CGFloat = 8
    static let md: CGFloat = 12
    static let lg: CGFloat = 16
    static let xl: CGFloat = 24
    static let xxl: CGFloat = 32
}

/// Corner radii.
enum Radius {
    static var xs: CGFloat { AppStyle.isTerminal ? 1 : 2 }                          // tiny marks: bars, heatmap cells
    static var sm: CGFloat { AppStyle.isTerminal ? 2 : AppStyle.isOrbit ? 8 : 6 }     // chips, small buttons, tiles
    static var md: CGFloat { AppStyle.isTerminal ? 2 : AppStyle.isOrbit ? 10 : 8 }    // banners, inputs, rows
    static var lg: CGFloat { AppStyle.isTerminal ? 3 : AppStyle.isOrbit ? 16 : 12 }   // cards (Terminal square, Orbit round)
}

/// Icon sizes (SF Symbols point sizes) and icon-button hit area.
enum IconSize {
    static let small: CGFloat = 11     // inside badges, captions
    static let regular: CGFloat = 14   // in rows and buttons
    static let large: CGFloat = 20     // tile icons
    static let empty: CGFloat = 30     // empty states
    static let button: CGFloat = 26    // icon-only button frame
}

/// Page-level layout shared by every screen.
enum Layout {
    static let page: CGFloat = Space.xl         // padding around a page's content
    static let gap: CGFloat = Space.lg          // between cards
    static let cardPadding: CGFloat = Space.lg  // inside cards
    static var radius: CGFloat { Radius.lg }      // cards and panels
    static var smallRadius: CGFloat { Radius.md } // banners, inputs, chips
    static let maxContent: CGFloat = 1280       // overview pages don't stretch wider than this
    static let listColumn: CGFloat = 300        // the list in list + detail pages
    static let readingWidth: CGFloat = 560      // longest line for paragraphs (AI summaries, insights): ~75 characters
    static let actionsHeight: CGFloat = 52      // the actions row at the top of a page
}

/// Sheet (dialog) widths: forms use one of these so dialogs don't vary randomly.
enum SheetWidth {
    static let form: CGFloat = 480      // standard editor (task, habit, goal, memory…)
    static let wide: CGFloat = 560      // editors with long text (notes, events, agent tasks)
}

/// Typography: one style per role. (System font; sizes follow macOS text styles so Dynamic Type works.)
extension Font {
    static let heroTitle = Font.largeTitle.weight(.semibold)  // one per app: the Dashboard greeting
    static let pageTitle = Font.title2.weight(.semibold)       // big heading inside a page (e.g. "Hello, sudo")
    static let sectionTitle = Font.headline                    // card and section titles
    static let cardTitle = Font.headline
    static let rowTitle = Font.body.weight(.medium)            // the main line of a list row
    static let bodyText = Font.body
    static let secondaryText = Font.callout                    // supporting sentences (use with .secondary)
    static let captionText = Font.caption                      // metadata, timestamps (use with .secondary)
    static let label = Font.subheadline.weight(.medium)        // form labels, small headings
    static let overline = Font.caption.weight(.semibold)       // UPPERCASE section labels inside panels
    static let metric = Font.title2.weight(.semibold).monospacedDigit()   // big numbers
    static let metricSmall = Font.headline.monospacedDigit()   // numbers in rows
    static let badge = Font.caption2.weight(.semibold)         // status badges and pills
    static let smallText = Font.caption2                       // the smallest text: chart axes, hour labels, footnotes
    static let display = Font.system(size: 42, weight: .semibold).monospacedDigit()  // one hero number per card (temperature)
}

// MARK: - Containers

/// Rounded card: surface colour, thin border, standard padding. Optional title row with icon and a link.
struct Card<Content: View>: View {
    var title: String?
    var icon: String?
    var fillHeight = false  // stretch to the row's height (e.g. a row of equal stat cards)
    var actionTitle: String? = nil  // a small link at the right of the title, e.g. "Open"
    var action: (() -> Void)? = nil
    var padding: CGFloat = Layout.cardPadding
    /// No surface or border: for a card's content shown inside a popover (the popover is already the surface).
    var plain = false
    @ViewBuilder var content: Content

    var body: some View {
        let stack = VStack(alignment: .leading, spacing: Space.md) {
            if title != nil || actionTitle != nil {
                HStack(alignment: .firstTextBaseline) {
                    if let title {
                        Label {
                            Text(title)
                        } icon: {
                            if let icon { Image(systemName: icon).foregroundStyle(.secondary) }
                        }
                        .font(.cardTitle)  // on the whole label, so the icon's weight matches the title
                    }
                    Spacer(minLength: Space.sm)
                    if let actionTitle, let action { LinkButton(title: actionTitle, action: action) }
                }
            }
            content
        }
        .padding(padding)
        .frame(maxWidth: .infinity, maxHeight: fillHeight ? .infinity : nil, alignment: .topLeading)
        if plain { stack } else { stack.cardBackground() }
    }
}

extension View {
    /// The card look (surface + border + radius) for custom containers.
    func cardBackground(radius: CGFloat = Layout.radius) -> some View {
        background(Theme.surface, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: radius, style: .continuous)
                .strokeBorder(Theme.border, style: AppStyle.isTerminal ? StrokeStyle(lineWidth: 1, dash: [6, 4])
                                                                         : StrokeStyle(lineWidth: 1)))
            .shadow(color: AppStyle.isOrbit ? Theme.glow.opacity(0.10) : .clear, radius: 14)  // Orbit: soft blue glow
    }

    /// A tile inside a card (rows, chips, nested panels).
    func insetBackground(radius: CGFloat = Radius.md) -> some View {
        background(Theme.surfaceSecondary, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
    }

    /// Tinted panel for highlighted content (alerts, the active timer…).
    func tintedPanel(_ tint: Color, radius: CGFloat = Layout.radius) -> some View {
        background(tint.opacity(0.10), in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: radius, style: .continuous).strokeBorder(tint.opacity(0.35)))
    }
}

/// A scrolling page under a PageActions row: content aligned with the row (same side margins), standard gaps.
struct PageScroll<Content: View>: View {
    var spacing: CGFloat = Layout.gap
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: spacing) { content }
                .padding(.horizontal, Layout.page)
                .padding(.top, Space.xs)
                .padding(.bottom, Layout.page)
                .pageWidth()
        }
    }
}

/// The row at the top of a page: filters/segments on the left, actions on the right. Same height and padding on
/// every page (the page title stays in the window toolbar).
struct PageActions<Leading: View, Trailing: View>: View {
    @ViewBuilder var leading: Leading
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(spacing: Space.md) {
            leading
            Spacer(minLength: Space.sm)
            trailing
        }
        .controlSize(.regular)
        .padding(.horizontal, Layout.page)
        .frame(minHeight: Layout.actionsHeight)
    }
}

extension PageActions where Trailing == EmptyView {
    init(@ViewBuilder leading: () -> Leading) {
        self.leading = leading()
        self.trailing = EmptyView()
    }
}

/// Tabs inside a page (Academics, Agent…): a segmented control sized to its content.
struct PageTabs<T: Hashable & Identifiable & RawRepresentable>: View where T.RawValue == String {
    @Binding var selection: T
    let tabs: [T]
    /// What VoiceOver calls the tabs (the label is hidden on screen).
    var label: String = "Section"

    var body: some View {
        Picker(label, selection: $selection) {
            ForEach(tabs) { Text($0.rawValue).tag($0) }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .fixedSize()
    }
}

/// Section heading inside a page or panel: title, optional subtitle, optional trailing content.
struct SectionHeader<Trailing: View>: View {
    let title: String
    var subtitle: String? = nil
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(title).font(.sectionTitle)
                if let subtitle { Text(subtitle).font(.captionText).foregroundStyle(.secondary) }
            }
            Spacer(minLength: Space.sm)
            trailing
        }
    }
}

extension SectionHeader where Trailing == EmptyView {
    init(_ title: String, subtitle: String? = nil) {
        self.title = title
        self.subtitle = subtitle
        self.trailing = EmptyView()
    }
}

/// Small uppercase label for parts of a detail view ("FINDINGS", "SOURCES").
struct Overline: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View {
        Text(text).font(.overline).foregroundStyle(.secondary).textCase(.uppercase)
    }
}

// MARK: - Data display

/// A number with a label; optional icon (or progress ring), tint and note. The one stat tile for every page.
struct StatTile: View {
    let value: String
    let label: String
    var icon: String? = nil
    var color: Color = Theme.accent
    var note: String? = nil
    var progress: Double? = nil  // 0...1: draws a ring instead of the icon
    var valueColor: Color? = nil

    init(value: String, label: String, icon: String? = nil, color: Color = Theme.accent, note: String? = nil,
         progress: Double? = nil, valueColor: Color? = nil) {
        self.value = value; self.label = label; self.icon = icon; self.color = color; self.note = note
        self.progress = progress; self.valueColor = valueColor
    }

    var body: some View {
        Card(fillHeight: true, padding: Space.md) {
            HStack(alignment: .top, spacing: Space.sm) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(value).font(.metric).foregroundStyle(valueColor ?? .primary).lineLimit(1).minimumScaleFactor(0.7)
                    Text(label).font(.secondaryText).foregroundStyle(.secondary).lineLimit(1)
                    if let note { Text(note).font(.captionText).foregroundStyle(Theme.textMuted).lineLimit(1) }
                }
                Spacer(minLength: 0)
                if let progress {
                    ZStack {
                        Circle().stroke(color.opacity(0.2), lineWidth: 4)
                        Circle().trim(from: 0, to: max(0.001, min(1, progress)))
                            .stroke(color, style: StrokeStyle(lineWidth: 4, lineCap: .round))
                            .rotationEffect(.degrees(-90))
                    }
                    .frame(width: 26, height: 26)
                } else if let icon {
                    Image(systemName: icon)
                        .font(.system(size: IconSize.regular, weight: .semibold))
                        .foregroundStyle(color)
                        .frame(width: 30, height: 30)
                        .background(color.opacity(0.15), in: Circle())
                }
            }
            .frame(maxHeight: .infinity, alignment: .top)
        }
    }
}

/// Cards side by side when there's room, stacked in one column when the window is narrow (no horizontal overflow).
/// Side by side, every card is offered the row's height, so cards with `fillHeight` line up; `weights` sets their
/// relative widths (e.g. [3, 2] gives the first card 60 %). Stacked, cards keep their order.
struct AdaptiveColumns: SwiftUI.Layout {
    var weights: [CGFloat] = []
    var minColumnWidth: CGFloat = 300
    var spacing: CGFloat = Layout.gap

    private func sideBySide(_ width: CGFloat, _ n: Int) -> Bool {
        n > 1 && width >= minColumnWidth * CGFloat(n) + spacing * CGFloat(n - 1)
    }

    private func widths(_ total: CGFloat, _ n: Int) -> [CGFloat] {
        let w = (0..<n).map { $0 < weights.count ? max(weights[$0], 0.1) : 1 }
        let sum = w.reduce(0, +)
        let available = total - spacing * CGFloat(n - 1)
        return w.map { available * $0 / sum }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard !subviews.isEmpty else { return .zero }
        let width = proposal.width ?? minColumnWidth * CGFloat(subviews.count)
        if sideBySide(width, subviews.count) {
            let ws = widths(width, subviews.count)
            let h = zip(subviews, ws).map { $0.sizeThatFits(ProposedViewSize(width: $1, height: nil)).height }.max() ?? 0
            return CGSize(width: width, height: h)
        }
        let heights = subviews.map { $0.sizeThatFits(ProposedViewSize(width: width, height: nil)).height }
        return CGSize(width: width, height: heights.reduce(0, +) + spacing * CGFloat(subviews.count - 1))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        if sideBySide(bounds.width, subviews.count) {
            var x = bounds.minX
            for (view, w) in zip(subviews, widths(bounds.width, subviews.count)) {
                view.place(at: CGPoint(x: x, y: bounds.minY), proposal: ProposedViewSize(width: w, height: bounds.height))
                x += w + spacing
            }
        } else {
            var y = bounds.minY
            for view in subviews {
                let h = view.sizeThatFits(ProposedViewSize(width: bounds.width, height: nil)).height
                view.place(at: CGPoint(x: bounds.minX, y: y), proposal: ProposedViewSize(width: bounds.width, height: h))
                y += h + spacing
            }
        }
    }
}

/// A compact number for summary rows (the Dashboard's welcome section): an icon or a progress ring, the value and a
/// short label. Use StatTile when the number needs a card of its own.
struct MetricChip: View {
    let value: String
    let label: String
    var icon: String? = nil
    var tint: Color = Theme.accent
    var progress: Double? = nil  // 0...1: draws a ring instead of the icon

    var body: some View {
        HStack(spacing: Space.sm) {
            Group {
                if let progress {
                    ZStack {
                        Circle().stroke(tint.opacity(0.2), lineWidth: 3)
                        Circle().trim(from: 0, to: max(0.001, min(1, progress)))
                            .stroke(tint, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                            .rotationEffect(.degrees(-90))
                    }
                    .padding(Space.xs)
                } else if let icon {
                    Image(systemName: icon).font(.system(size: IconSize.small + 1, weight: .semibold)).foregroundStyle(tint)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(tint.opacity(0.15), in: Circle())
                }
            }
            .frame(width: IconSize.button, height: IconSize.button)
            VStack(alignment: .leading, spacing: 0) {
                Text(value).font(.metricSmall).lineLimit(1)
                Text(label).font(.captionText).foregroundStyle(.secondary).lineLimit(1)
            }
        }
        .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
        .frame(maxWidth: .infinity, alignment: .leading)
        .insetBackground()
        .accessibilityElement(children: .combine)
    }
}

/// A thin horizontal bar for a share or progress (0...1). Never shows less than a sliver, so small values stay visible.
struct ProgressBar: View {
    let value: Double
    var tint: Color = Theme.accent
    var height: CGFloat = 6

    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                Capsule().fill(Theme.textMuted.opacity(0.18))
                Capsule().fill(tint).frame(width: max(height / 2, g.size.width * min(1, max(0, value))))
            }
        }
        .frame(height: height)
        .accessibilityValue("\(Int((min(1, max(0, value)) * 100).rounded())) percent")
    }
}

/// A small clickable status for a status strip: a coloured dot, a short text, and an action (often a popover).
struct StatusChip: View {
    let icon: String
    let text: String
    var tint: Color = Theme.textMuted
    var action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.sm) {
                Circle().fill(tint).frame(width: 7, height: 7)
                Image(systemName: icon).font(.system(size: IconSize.small)).foregroundStyle(.secondary)
                Text(text).font(.captionText).lineLimit(1)
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.xs)
            .background(hovering ? Theme.hover : .clear, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.border))
            .contentShape(Capsule())
        }
        .buttonStyle(.press)
        .onHover { hovering = $0 }
    }
}

/// A row of equal stat tiles.
struct StatRow<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        HStack(alignment: .top, spacing: Layout.gap) { content }
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Pill with a meaning colour: statuses, priorities, tags.
struct StatusBadge: View {
    let text: String
    var color: Color = Theme.textSecondary
    var icon: String? = nil

    var body: some View {
        HStack(spacing: Space.xs) {
            if let icon { Image(systemName: icon).font(.system(size: 9, weight: .bold)) }
            Text(text)
        }
        .font(.badge)
        .lineLimit(1)
        .padding(.horizontal, Space.sm).padding(.vertical, Space.xxs)
        .foregroundStyle(color)
        .background(color.opacity(0.15), in: Capsule())
    }
}

extension Priority {
    /// Low and Normal stay neutral; High is orange; red only for Urgent (and overdue dates).
    var tint: Color {
        switch self {
        case .low: Theme.textMuted
        case .medium: Theme.textSecondary
        case .high: Theme.warning
        case .urgent: Theme.danger
        }
    }
    var icon: String {
        switch self {
        case .low: "arrow.down"
        case .medium: "minus"
        case .high: "exclamationmark"
        case .urgent: "exclamationmark.2"
        }
    }
}

struct PriorityBadge: View {
    let priority: Priority
    var color: Color { priority.tint }
    var body: some View { StatusBadge(text: priority.label, color: color) }
}

struct StatusDot: View {
    let ok: Bool
    var body: some View {
        Circle().fill(ok ? Theme.success : Theme.danger).frame(width: 8, height: 8)
    }
}

// MARK: - Buttons

/// Accent link with a chevron ("All ›", "Calendar ›").
struct LinkButton: View {
    let title: String
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.xxs) {
                Text(title)
                Image(systemName: "chevron.right").font(.caption2.weight(.semibold))
            }
            .font(.callout)
        }
        .buttonStyle(.borderless)
        .foregroundStyle(Theme.accent)
    }
}

/// Icon-only button: fixed square hit area, secondary colour, hover highlight, tooltip required.
struct IconButton: View {
    let icon: String
    let help: String
    var role: ButtonRole? = nil
    var tint: Color? = nil
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(role: role, action: action) {
            Image(systemName: icon)
                .font(.system(size: IconSize.regular, weight: .medium))
                .foregroundStyle(tint ?? (role == .destructive ? Theme.danger : Color.secondary))
                .frame(width: IconSize.button, height: IconSize.button)
                .background(hovering ? Theme.hover : .clear, in: RoundedRectangle(cornerRadius: Radius.sm, style: .continuous))
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .onHover { hovering = $0 }
        .help(help)
        .accessibilityLabel(help)
    }
}

extension View {
    /// Overview pages: on a very wide window the content stops at `Layout.maxContent` and sits in the middle, so
    /// cards and lines of text don't stretch across the screen. `PageScroll` does this; give the page's
    /// `PageActions` the same so the buttons line up with the content.
    func pageWidth() -> some View {
        frame(maxWidth: Layout.maxContent, alignment: .leading).frame(maxWidth: .infinity)
    }

    /// Primary action of a page or sheet (one per area): filled accent button.
    func primaryAction() -> some View { buttonStyle(.borderedProminent) }
    /// Secondary actions: standard bordered button.
    func secondaryAction() -> some View { buttonStyle(.bordered) }
    /// Tertiary actions: plain text button in the accent colour.
    func tertiaryAction() -> some View { buttonStyle(.borderless).foregroundStyle(Theme.accent) }
}

/// Button content that swaps to a spinner while working.
struct LoadingLabel: View {
    let title: String
    var icon: String? = nil
    let loading: Bool
    var body: some View {
        HStack(spacing: Space.sm) {
            if loading { ProgressView().controlSize(.small) } else if let icon { Image(systemName: icon) }
            Text(title)
        }
    }
}

// MARK: - Feedback

/// Inline error banner with an optional dismiss and an optional "Try Again" (give one wherever the failed action
/// can simply be run again). VoiceOver reads it out when it appears.
struct ErrorBanner: View {
    let message: String
    var onDismiss: (() -> Void)?
    var onRetry: (() -> Void)? = nil

    var body: some View {
        Banner(message: message, icon: "exclamationmark.circle.fill", color: Theme.warning, onDismiss: onDismiss,
               onRetry: onRetry)
    }
}

/// Inline banner: icon, message, optional "Try Again" and dismiss. Use the meaning colours.
struct Banner: View {
    let message: String
    var icon: String = "info.circle.fill"
    var color: Color = Theme.info
    var onDismiss: (() -> Void)? = nil
    var onRetry: (() -> Void)? = nil

    var body: some View {
        HStack(alignment: .top, spacing: Space.sm) {
            Image(systemName: icon).foregroundStyle(color).accessibilityHidden(true)
            Text(message).font(.secondaryText).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            if let onRetry { Button("Try Again", action: onRetry).secondaryAction().controlSize(.small) }
            if let onDismiss { IconButton(icon: "xmark", help: "Dismiss", action: onDismiss).padding(-Space.xs) }
        }
        .padding(Space.md)
        .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: Radius.md, style: .continuous))
        .onAppear { AccessibilityNotification.Announcement(message).post() }
        .onChange(of: message) { AccessibilityNotification.Announcement(message).post() }
    }
}

/// Empty state for pages and lists: an icon, a title, one sentence and an optional action.
struct EmptyState: View {
    let icon: String
    let title: String
    var message: String? = nil
    var actionTitle: String? = nil
    var action: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: Space.sm) {
            Image(systemName: icon).font(.system(size: IconSize.empty, weight: .light)).foregroundStyle(Theme.textMuted)
            Text(title).font(.sectionTitle)
            if let message {
                Text(message).font(.secondaryText).foregroundStyle(.secondary)
                    .multilineTextAlignment(.center).frame(maxWidth: 380)
            }
            if let actionTitle, let action { Button(actionTitle, action: action).primaryAction().padding(.top, Space.xs) }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Space.xxl)
    }
}

/// Small empty state inside a card ("Nothing due").
struct CardEmpty: View {
    let icon: String
    let text: String

    var body: some View {
        HStack(spacing: Space.sm) {
            Image(systemName: icon).foregroundStyle(Theme.textMuted)
            Text(text).font(.secondaryText).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, minHeight: 60)
    }
}

/// Centered spinner with a short label, for whole areas that are loading.
struct LoadingState: View {
    var text: String = "Loading…"
    var body: some View {
        VStack(spacing: Space.sm) {
            ProgressView().controlSize(.regular)
            Text(text).font(.captionText).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, minHeight: 120)
    }
}

// MARK: - Inputs

/// Search box that lives in the page (not the window's top bar).
struct SearchField: View {
    let prompt: String
    @Binding var text: String
    var onSubmit: (() -> Void)? = nil

    var body: some View {
        HStack(spacing: Space.sm) {
            Image(systemName: "magnifyingglass").font(.system(size: 12)).foregroundStyle(.secondary)
            TextField(prompt, text: $text, prompt: Text(prompt)).textFieldStyle(.plain).labelsHidden()
                .onSubmit { onSubmit?() }
            if !text.isEmpty {
                Button { text = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                    .buttonStyle(.press).help("Clear")
            }
        }
        .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
        .background(Theme.surfaceSecondary, in: RoundedRectangle(cornerRadius: Radius.md, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Radius.md, style: .continuous).strokeBorder(Theme.border))
    }
}

/// The list column of a list + detail page (Notes, AI Assistant, Users, Agent notes/reports): standard width,
/// a header area (search, filters, add button) and the list below.
struct ListColumn<Header: View, Content: View>: View {
    var width: CGFloat = Layout.listColumn
    @ViewBuilder var header: Header
    @ViewBuilder var content: Content

    var body: some View {
        VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: Space.sm) { header }
                .padding(.horizontal, Space.md).padding(.top, Space.md).padding(.bottom, Space.sm)
            content
        }
        .frame(width: width)
        .frame(maxHeight: .infinity, alignment: .top)
    }
}

// MARK: - Misc shared patterns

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

extension View {
    /// Makes a drawn item (a row, a calendar block, a grid cell) work like a button for everyone, not only for mouse
    /// clicks: Tab reaches it, Return or Space presses it, and VoiceOver calls it a button with `label`.
    /// Use instead of a bare `.onTapGesture` on anything that opens or changes something.
    func pressable(_ label: String? = nil, action: @escaping () -> Void) -> some View {
        modifier(Pressable(label: label, action: action))
    }

    /// A selectable row in a page's list (Notes, chats, classes, Users, agent notes/reports). The app draws the
    /// selection itself in the theme's accent (macOS would always use its system blue). Use in a List without a
    /// `selection:` binding.
    func selectableRow(_ selected: Bool, action: @escaping () -> Void) -> some View {
        modifier(SelectableRow(selected: selected, action: action))
    }
}

private struct Pressable: ViewModifier {
    let label: String?
    let action: () -> Void

    func body(content: Content) -> some View {
        let base = content
            .contentShape(Rectangle())
            .onTapGesture(perform: action)
            .focusable()
            .onKeyPress(.return) { action(); return .handled }
            .onKeyPress(.space) { action(); return .handled }
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { action() }
        if let label {
            base.accessibilityElement(children: .ignore).accessibilityLabel(label)
        } else {
            base
        }
    }
}

private struct SelectableRow: ViewModifier {
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    func body(content: Content) -> some View {
        content
            .foregroundStyle(selected ? Theme.onAccent : Theme.textPrimary)
            .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(selected ? Theme.accent : hovering ? Theme.hover : .clear,
                        in: RoundedRectangle(cornerRadius: Radius.sm, style: .continuous))
            .pressable(action: action)
            .onHover { hovering = $0 }
            .listRowInsets(EdgeInsets(top: 1, leading: Space.xs, bottom: 1, trailing: Space.xs))
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
            .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// One item in the main sidebar: icon + title, accent fill when selected, hover highlight, optional count badge.
/// `count` shows a plain muted number (item counts in a page's navigation column); `badge` is an attention pill.
struct SidebarRow: View {
    let title: String
    let icon: String
    var selected = false
    var badge = 0
    var count: Int? = nil
    var iconColor: Color? = nil
    /// The list has keyboard focus and this is the selected row: drawn with the system focus ring colour.
    var focused = false
    var action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.sm) {
                Image(systemName: icon)
                    .font(.system(size: IconSize.regular, weight: selected ? .semibold : .regular))
                    .foregroundStyle(selected ? Theme.onAccent : iconColor ?? Theme.accent)
                    .frame(width: 20)
                Text(title)
                    .fontWeight(selected ? .semibold : .regular)
                    .foregroundStyle(selected ? Theme.onAccent : Theme.textPrimary)
                    .lineLimit(1)
                Spacer(minLength: Space.xs)
                if let count, count > 0 {
                    Text("\(count)").font(.captionText.monospacedDigit())
                        .foregroundStyle(selected ? Theme.onAccent.opacity(0.85) : Theme.textMuted)
                }
                if badge > 0 {
                    Text("\(badge)").font(.badge)
                        .padding(.horizontal, Space.sm).padding(.vertical, 1)
                        .foregroundStyle(selected ? Theme.accent : Theme.onWarning)
                        .background(selected ? Theme.onAccent : Theme.warning, in: Capsule())
                }
            }
            .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(selected ? Theme.accent : hovering ? Theme.hover : .clear,
                        in: RoundedRectangle(cornerRadius: Radius.sm, style: .continuous))
            .overlay {
                if focused {
                    RoundedRectangle(cornerRadius: Radius.sm, style: .continuous)
                        .strokeBorder(Color(nsColor: .keyboardFocusIndicatorColor), lineWidth: 2)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .onHover { hovering = $0 }
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityValue(badge > 0 ? "\(badge) waiting" : "")
    }
}

/// A row pinned to the bottom of a sidebar-style list (Settings in the main sidebar, New chat in the
/// chat list). Looks like a list row and highlights when its screen is showing.
struct BottomBarButton: View {
    let title: String
    let icon: String
    var selected = false
    var shortcut: KeyboardShortcut?
    var help: String?
    var background: Color = Theme.background
    var action: () -> Void
    @State private var hovering = false

    var body: some View {
        VStack(spacing: 0) {
            ThemeLine()
            Button(action: action) {
                Label(title, systemImage: icon)
                    .foregroundStyle(selected ? Theme.onAccent : Theme.textPrimary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.sm).padding(.vertical, Space.sm)
                    .background(selected ? Theme.accent : hovering ? Theme.hover : .clear,
                                in: RoundedRectangle(cornerRadius: Radius.sm, style: .continuous))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            .onHover { hovering = $0 }
            .keyboardShortcut(shortcut)
            .help(help ?? title)
            .padding(.horizontal, Space.md)
            .frame(height: BottomBar.height - 1)  // minus the divider
        }
        .background(background)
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
                    .padding(.horizontal, Space.xl - 4).padding(.top, Space.lg).padding(.bottom, Space.xxs)
            }
        }
    }
}

extension View {
    /// Title at the top of an editor sheet ("New Habit", "Edit Task"…).
    func sheetTitle(_ title: String) -> some View { modifier(SheetTitle(title: title)) }

    /// Ask before deleting. `item` non-nil shows the dialog; the title names the thing being deleted. `action` is the
    /// destructive button's verb: keep the one the menu used ("Remove" for "Remove from Library…").
    func confirmDelete<T>(_ item: Binding<T?>, title: @escaping (T) -> String,
                          message: String = "This can’t be undone.", action: String = "Delete",
                          perform: @escaping (T) -> Void) -> some View {
        confirmationDialog(item.wrappedValue.map(title) ?? "Delete?",
                           isPresented: Binding(get: { item.wrappedValue != nil }, set: { if !$0 { item.wrappedValue = nil } }),
                           titleVisibility: .visible, presenting: item.wrappedValue) { value in
            Button(action, role: .destructive) { perform(value) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in Text(message) }
    }
}

/// The app's switch: label on the left, switch at the far right edge (same as Settings rows), everywhere.
struct TrailingSwitchStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: Space.sm) {
            configuration.label
            Spacer(minLength: Space.sm)
            Toggle("", isOn: configuration.$isOn).labelsHidden().toggleStyle(.switch)
                .accessibilityHidden(true)
        }
        // One switch for VoiceOver, named by the row's label (the inner switch has no name of its own).
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isToggle)
        .accessibilityValue(configuration.isOn ? "On" : "Off")
        .accessibilityAction { configuration.isOn.toggle() }
    }
}

extension ToggleStyle where Self == TrailingSwitchStyle {
    static var trailingSwitch: TrailingSwitchStyle { TrailingSwitchStyle() }
}


// MARK: - Undo toast

/// A short message at the bottom of a page with an Undo button ("Completed “Essay” · Undo"). Disappears by itself.
struct UndoToastData: Identifiable, Equatable {
    let id = UUID()
    let message: String
    var icon: String = "checkmark.circle.fill"
    let undo: (@MainActor () -> Void)?
    static func == (a: Self, b: Self) -> Bool { a.id == b.id }
}

struct UndoToast: View {
    let data: UndoToastData
    let dismiss: () -> Void

    var body: some View {
        HStack(spacing: Space.md) {
            Image(systemName: data.icon).foregroundStyle(Theme.accent)
            Text(data.message).font(.callout).lineLimit(1)
            if let undo = data.undo {
                Button("Undo") { undo(); dismiss() }.tertiaryAction().keyboardShortcut("z", modifiers: .command)
            }
            IconButton(icon: "xmark", help: "Dismiss", action: dismiss).padding(-4)
        }
        .padding(.horizontal, Space.lg).padding(.vertical, Space.sm)
        .background(Theme.elevated, in: Capsule())
        .overlay(Capsule().strokeBorder(Theme.border))
        .shadow(color: .black.opacity(0.18), radius: 12, y: 4)
        .task(id: data.id) {
            try? await Task.sleep(for: .seconds(10))
            if !Task.isCancelled { dismiss() }
        }
    }
}

extension View {
    /// Shows `toast` at the bottom of the view.
    func undoToast(_ toast: Binding<UndoToastData?>) -> some View {
        overlay(alignment: .bottom) {
            if let t = toast.wrappedValue {
                UndoToast(data: t) { withAnimation(Motion.or(.snappy)) { toast.wrappedValue = nil } }
                    .padding(.bottom, Layout.page)
                    .transition(.slideIn(from: .bottom))
            }
        }
        .animation(Motion.or(.snappy), value: toast.wrappedValue)
    }
}
