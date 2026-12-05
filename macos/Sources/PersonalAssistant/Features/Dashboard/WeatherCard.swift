import SwiftUI

/// Dashboard weather: now, the next hours, what it means for you (summary, what to wear, what to bring,
/// changes to prepare for, your outdoor plans), today or tomorrow. Everything comes from the forecast; when the
/// weather service can't be reached, it says so instead of guessing.
struct WeatherCard: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    var openSettings: () -> Void

    @AppStorage("weatherDay") private var day = "today"
    @AppStorage("weatherExpanded") private var expanded = false
    @State private var report: WeatherReport?
    @State private var error: String?
    @State private var loading = true

    var body: some View {
        Card(title: "Weather", icon: "cloud.sun", actionTitle: report?.location?.name, action: openSettings) {
            if loading && report == nil {
                LoadingState(text: "Getting the forecast…")
            } else if let error {
                EmptyState(icon: "icloud.slash", title: "Weather unavailable",
                           message: error + " No forecast is shown rather than a guess.", actionTitle: "Try Again") {
                    Task { await load() }
                }
            } else if let r = report {
                if !r.enabled {
                    EmptyState(icon: "cloud.sun", title: "Weather is off", message: "Turn it on in Settings → Weather.",
                               actionTitle: "Open Settings", action: openSettings)
                } else if r.needsLocation == true {
                    EmptyState(icon: "location.slash", title: "Where are you?",
                               message: r.message, actionTitle: "Set Location", action: openSettings)
                } else if let c = r.current {
                    content(r, c)
                }
            }
        }
        .task(id: "\(day)|\(events.dataVersion)") { await load() }
        .task {  // keep it current while the dashboard is open
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(900))
                await load()
            }
        }
    }

    @ViewBuilder private func content(_ r: WeatherReport, _ c: WeatherReport.Current) -> some View {
        ForEach(r.alerts ?? [], id: \.self) { alertBanner($0) }

        // Now + the next hours side by side when there's room; in a narrow card the hours go below, and in a very
        // narrow one only the next six, so each hour keeps a readable width.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: Space.lg) {
                now(c).frame(width: 210, alignment: .leading)
                hours(r, perRow: 12)
            }
            VStack(alignment: .leading, spacing: Space.md) {
                now(c)
                hours(r, perRow: 12)
            }
            VStack(alignment: .leading, spacing: Space.md) {
                now(c)
                hours(r, perRow: 6)
            }
        }
        // Wraps onto more lines in a narrow card instead of being cut off.
        FlowLayout(spacing: Space.lg) {
            fact("thermometer.high", c.high.map { "High \($0)°" })
            fact("thermometer.low", c.low.map { "Low \($0)°" })
            fact("drop", c.precipProb.map { "Rain \($0)%" })
            fact("wind", "Wind \(c.wind)")
            fact("humidity", "Humidity \(c.humidity)%")
            if let uv = c.uv { fact("sun.max", "UV \(Int(uv.rounded()))") }
        }
        if r.stale == true {
            Label("Last forecast · service unreachable", systemImage: "clock.badge.exclamationmark")
                .font(.captionText).foregroundStyle(Theme.textSecondary)
        }

        Divider()

        // What it means, for today or tomorrow.
        HStack(spacing: Space.md) {
            Picker("Day", selection: $day) {
                Text("Today").tag("today")
                Text("Tomorrow").tag("tomorrow")
            }
            .pickerStyle(.segmented).labelsHidden().fixedSize()
            Spacer(minLength: Space.sm)
            Button { withAnimation(Motion.or(.snappy(duration: 0.25))) { expanded.toggle() } } label: {
                Label(expanded ? "Less" : "More", systemImage: expanded ? "chevron.up" : "chevron.down")
                    .font(.secondaryText)
            }
            .buttonStyle(.borderless)
        }
        if let a = r.analysis {
            Text(a.summary).font(.secondaryText).foregroundStyle(a.available ? .primary : .secondary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: Layout.readingWidth, alignment: .leading)
        }
        if let a = r.analysis, a.available {
            // Three panels side by side, or stacked when the card is too narrow for three readable columns.
            AdaptiveColumns(minColumnWidth: 180, spacing: Space.md) {
                panel("What to wear", icon: "tshirt") {
                    ForEach(a.wear ?? [], id: \.self) { w in
                        Label { Text(w).fixedSize(horizontal: false, vertical: true) } icon: {
                            Image(systemName: "circle.fill").font(.system(size: 5)).foregroundStyle(.secondary)
                        }
                    }
                }
                panel("Bring", icon: "bag") {
                    let bring = a.bring ?? []
                    if bring.isEmpty {
                        Text("Nothing extra needed.").foregroundStyle(.secondary)
                    } else {
                        FlowChips(items: bring)
                    }
                }
                panel("Prepare for", icon: "exclamationmark.bubble") {
                    let changes = a.changes ?? []
                    if changes.isEmpty {
                        Text("No big changes expected.").foregroundStyle(.secondary)
                    }
                    ForEach(changes.prefix(expanded ? 10 : 3), id: \.self) { ch in
                        Label { Text(ch.text).fixedSize(horizontal: false, vertical: true) } icon: {
                            Image(systemName: icon(ch.kind)).foregroundStyle(color(ch.severity))
                        }
                    }
                }
            }
            if let notes = a.events, !notes.isEmpty {
                panel("Your plans", icon: "calendar") {
                    ForEach(notes, id: \.self) { n in
                        Label { Text(n.text).fixedSize(horizontal: false, vertical: true) } icon: {
                            Image(systemName: "calendar.badge.exclamationmark").foregroundStyle(color(n.severity))
                        }
                    }
                }
            }
            if expanded {
                if let segs = a.segments, !segs.isEmpty {
                    HStack(spacing: Space.md) {
                        ForEach(segs, id: \.self) { s in
                            VStack(spacing: Space.xs) {
                                Text(s.name).font(.captionText).foregroundStyle(.secondary)
                                Image(systemName: s.symbol).symbolRenderingMode(.multicolor).font(.title3).frame(height: 24)
                                Text(s.temp).font(.secondaryText.monospacedDigit())
                                Text(s.condition).font(.smallText).foregroundStyle(.secondary).lineLimit(1).help(s.condition)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(Space.sm).insetBackground(radius: Layout.smallRadius)
                        }
                    }
                }
                // The next days in a row, or one per line when the card is too narrow for that.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.lg) {
                        ForEach(r.daily ?? [], id: \.self) { d in dayCell(d).fixedSize() }
                        Spacer(minLength: 0)
                    }
                    VStack(alignment: .leading, spacing: Space.xs) {
                        ForEach(r.daily ?? [], id: \.self) { d in dayCell(d) }
                    }
                }
                Text("Gusts \(c.gust) · Source: \(r.provider ?? "weather service")"
                     + (r.location?.source == "device" ? " · your Mac’s location" : ""))
                    .font(.captionText).foregroundStyle(.secondary)
            }
        }
    }

    // MARK: Pieces

    /// The alert: the event and when it ends, then the headline (wrapped, so it can be read without a mouse).
    private func alertBanner(_ a: WeatherReport.Alert) -> some View {
        let severe = ["Extreme", "Severe"].contains(a.severity ?? "")
        let tint: Color = severe ? Theme.danger : Theme.warning
        return VStack(alignment: .leading, spacing: Space.xs) {
            HStack(spacing: Space.sm) {
                Image(systemName: "exclamationmark.triangle").foregroundStyle(tint)
                Text(a.event ?? "Weather alert").fontWeight(.semibold)
                if let until = alertEnd(a.ends) { Text("until \(until)").foregroundStyle(.secondary) }
                Spacer(minLength: 0)
                Text("National Weather Service").font(.captionText).foregroundStyle(Theme.textMuted)
            }
            if let h = a.headline, !h.isEmpty {
                Text(h).font(.captionText).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
        .font(.secondaryText)
        .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
        .tintedPanel(tint, radius: Layout.smallRadius)
        .accessibilityElement(children: .combine)
    }

    private func now(_ c: WeatherReport.Current) -> some View {
        HStack(alignment: .center, spacing: Space.md) {
            Image(systemName: c.symbol).symbolRenderingMode(.multicolor).font(.system(size: 46))
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text("\(c.temp)°").font(.display)
                Text("Feels \(c.feels)° · \(c.condition)").font(.secondaryText).foregroundStyle(.secondary)
            }
        }
    }

    private func hours(_ r: WeatherReport, perRow: Int) -> some View {
        let all = r.hourly ?? []
        return VStack(spacing: Space.sm) {
            hourRow(Array(all.prefix(perRow)))
            if expanded, all.count > perRow {
                Divider()
                hourRow(Array(all.dropFirst(perRow).prefix(perRow)))
            }
        }
        .padding(.vertical, Space.sm).padding(.horizontal, Space.sm)
        .insetBackground(radius: Layout.smallRadius)
    }

    private func hourRow(_ hours: [WeatherReport.HourF]) -> some View {
        HStack(spacing: 0) {
            ForEach(hours, id: \.self) { h in
                VStack(spacing: Space.xs) {
                    Text(hourLabel(h.time)).font(.smallText).foregroundStyle(.secondary)
                    Image(systemName: h.symbol).symbolRenderingMode(.multicolor).font(.title3).frame(height: 22)
                    Text("\(h.temp)°").font(.secondaryText.monospacedDigit())
                    HStack(spacing: Space.xxs) {
                        if h.precipProb >= 10 { Text("\(h.precipProb)%").foregroundStyle(Theme.info) }
                        if h.windy { Image(systemName: "wind").foregroundStyle(.secondary) }
                    }
                    .font(.smallText.monospacedDigit()).frame(height: 12)
                }
                .frame(minWidth: 40, maxWidth: .infinity)  // narrower than this and the numbers collide
            }
        }
    }

    private func dayCell(_ d: WeatherReport.DayF) -> some View {
        HStack(spacing: Space.sm) {
            Image(systemName: d.symbol).symbolRenderingMode(.multicolor)
            Text(dayLabel(d.date))
            Text("\(d.high)° / \(d.low)°").monospacedDigit()
            Text("\(d.precipProb)%").foregroundStyle(Theme.info).font(.captionText)
        }
        .font(.secondaryText)
    }

    @ViewBuilder private func fact(_ icon: String, _ text: String?) -> some View {
        if let text {
            Label(text, systemImage: icon).font(.captionText).foregroundStyle(.secondary)
        }
    }

    private func panel<C: View>(_ title: String, icon: String, @ViewBuilder content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            Label(title, systemImage: icon).font(.label)
            VStack(alignment: .leading, spacing: Space.sm) { content() }.font(.secondaryText)
        }
        .padding(Space.md)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .insetBackground(radius: Layout.smallRadius)
    }

    /// "2026-11-29T19:00:00-08:00" → "7:00 PM" (or "Mon 7:00 PM" when not today).
    private func alertEnd(_ iso: String?) -> String? {
        guard let iso else { return nil }
        let f = ISO8601DateFormatter()
        guard let d = f.date(from: iso) else { return nil }
        let t = AppTime.time(d)
        return AppTime.calendar.isDateInToday(d) ? t : AppTime.style(.dateTime.weekday(.abbreviated)).format(d) + " " + t
    }

    private func icon(_ kind: String) -> String {
        switch kind {
        case "temp_drop": "thermometer.low"
        case "temp_rise": "thermometer.high"
        case "rain": "cloud.rain"
        case "snow": "snowflake"
        case "ice": "exclamationmark.triangle"
        case "storm": "cloud.bolt"
        case "wind": "wind"
        case "uv": "sun.max"
        default: "thermometer.medium"
        }
    }

    private func color(_ severity: String) -> Color {
        severity == "warning" ? Theme.danger : severity == "notice" ? Theme.warning : .secondary
    }

    /// "2026-11-29T17:00:00" (local time at the location) → "5p".
    private func hourLabel(_ iso: String) -> String {
        guard let h = Int(iso.dropFirst(11).prefix(2)) else { return "" }
        return h == 0 ? "12a" : h < 12 ? "\(h)a" : h == 12 ? "12p" : "\(h - 12)p"
    }

    private func dayLabel(_ s: String) -> String {
        guard let d = DayString.date(s) else { return s }
        if AppTime.calendar.isDateInToday(d) { return "Today" }
        if AppTime.calendar.isDateInTomorrow(d) { return "Tomorrow" }
        return AppTime.style(.dateTime.weekday(.wide)).format(d)
    }

    private func load() async {
        guard let api else { return }
        defer { loading = false }
        do {
            // dashboard: the weather notes never mention classes or other academic events
            report = try await api.get("/weather", query: ["day": day, "dashboard": "true"])
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = "Couldn’t get the forecast. Check your internet connection, then try again. (\(error.localizedDescription))"
        }
    }
}

/// Small capsules that wrap onto new lines.
private struct FlowChips: View {
    let items: [String]
    var body: some View {
        FlowLayout(spacing: Space.sm) {
            ForEach(items, id: \.self) { b in
                Text(b).font(.captionText.weight(.medium))
                    .padding(.horizontal, Space.sm).padding(.vertical, Space.xs)
                    .background(Theme.accent.opacity(0.18), in: Capsule())
            }
        }
    }
}

struct FlowLayout: SwiftUI.Layout {
    var spacing: CGFloat = Space.sm
    func sizeThatFits(proposal: ProposedViewSize, subviews: LayoutSubviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, row: CGFloat = 0, widest: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0 && x + s.width > width { x = 0; y += row + spacing; row = 0 }
            x += s.width + spacing; row = max(row, s.height); widest = max(widest, x - spacing)
        }
        return CGSize(width: min(widest, width), height: y + row)
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: LayoutSubviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, row: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > bounds.minX && x + s.width > bounds.maxX { x = bounds.minX; y += row + spacing; row = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s))
            x += s.width + spacing; row = max(row, s.height)
        }
    }
}
