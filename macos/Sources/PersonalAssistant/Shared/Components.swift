import SwiftUI

/// Rounded card with a subtle border — the basic building block of the dashboard.
struct Card<Content: View>: View {
    var title: String?
    var icon: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let title {
                Label {
                    Text(title).font(.headline)
                } icon: {
                    if let icon { Image(systemName: icon).foregroundStyle(.secondary) }
                }
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(.separator.opacity(0.6)))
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
