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
                HStack { ProgressView().controlSize(.small); Text("Getting the forecast…").foregroundStyle(.secondary) }
            } else if let error {
                EmptyState(icon: "icloud.slash", title: "Weather unavailable",
                           message: error + " No forecast is shown rather than a guess.", actionTitle: "Try again") {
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
        if let alerts = r.alerts, !alerts.isEmpty {
            ForEach(alerts, id: \.self) { a in
                Label { Text("**\(a.event ?? "Weather alert")** — \(a.headline ?? "")").lineLimit(3) }
                    icon: { Image(systemName: "exclamationmark.triangle.fill") }
                    .font(.callout).foregroundStyle(.white)
                    .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.red.opacity(0.75), in: RoundedRectangle(cornerRadius: Layout.smallRadius))
            }
        }
        HStack(alignment: .top, spacing: 24) {
            // Now
            HStack(alignment: .center, spacing: 12) {
                Image(systemName: c.symbol).symbolRenderingMode(.multicolor).font(.system(size: 44))
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(c.temp)°").font(.system(size: 40, weight: .semibold)).monospacedDigit()
                    Text("Feels \(c.feels)° · \(c.condition)").font(.callout).foregroundStyle(.secondary)
                    Text([c.high.map { "H \($0)°" }, c.low.map { "L \($0)°" }, c.precipProb.map { "Rain \($0)%" },
                          "Wind \(c.wind)"].compactMap { $0 }.joined(separator: "  ·  "))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            .frame(minWidth: 260, alignment: .leading)
            // Next hours
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 14) {
                    ForEach((r.hourly ?? []).prefix(expanded ? 24 : 12), id: \.self) { h in
                        VStack(spacing: 4) {
                            Text(hourLabel(h.time)).font(.caption2).foregroundStyle(.secondary)
                            Image(systemName: h.symbol).symbolRenderingMode(.multicolor).font(.title3).frame(height: 22)
                            Text("\(h.temp)°").font(.callout.monospacedDigit())
                            Text(h.precipProb >= 10 ? "\(h.precipProb)%" : " ")
                                .font(.caption2.monospacedDigit()).foregroundStyle(.blue)
                            if h.windy { Image(systemName: "wind").font(.caption2).foregroundStyle(.secondary) }
                        }
                        .frame(minWidth: 34)
                    }
                }
            }
            .frame(maxWidth: .infinity)
        }
        Divider()
        // What it means
        HStack {
            Picker("", selection: $day) {
                Text("Today").tag("today")
                Text("Tomorrow").tag("tomorrow")
            }
            .pickerStyle(.segmented).labelsHidden().frame(width: 200)
            Spacer()
            if r.stale == true { Label("Last forecast (service unreachable)", systemImage: "clock.badge.exclamationmark").font(.caption).foregroundStyle(.orange) }
            Button(expanded ? "Less" : "More") { withAnimation(.easeInOut(duration: 0.2)) { expanded.toggle() } }
                .buttonStyle(.borderless)
        }
        if let a = r.analysis, a.available {
            Text(a.summary).font(.callout)
            HStack(alignment: .top, spacing: 24) {
                VStack(alignment: .leading, spacing: 6) {
                    Label("What to wear", systemImage: "tshirt").font(.headline)
                    ForEach(a.wear ?? [], id: \.self) { Text("• " + $0).font(.callout).fixedSize(horizontal: false, vertical: true) }
                    if let bring = a.bring, !bring.isEmpty {
                        HStack(spacing: 6) {
                            Text("Bring:").font(.callout).foregroundStyle(.secondary)
                            ForEach(bring, id: \.self) { b in
                                Text(b).font(.caption.weight(.medium)).padding(.horizontal, 8).padding(.vertical, 3)
                                    .background(Color.accentColor.opacity(0.15), in: Capsule())
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                VStack(alignment: .leading, spacing: 6) {
                    Label("Weather changes to prepare for", systemImage: "arrow.triangle.swap").font(.headline)
                    let changes = a.changes ?? []
                    if changes.isEmpty {
                        Text("No significant changes expected.").font(.callout).foregroundStyle(.secondary)
                    }
                    ForEach(changes.prefix(expanded ? 10 : 3), id: \.self) { ch in
                        Label { Text(ch.text).fixedSize(horizontal: false, vertical: true) } icon: {
                            Image(systemName: icon(ch.kind)).foregroundStyle(color(ch.severity))
                        }
                        .font(.callout)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let notes = a.events, !notes.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Label("Your plans", systemImage: "calendar").font(.headline)
                    ForEach(notes, id: \.self) { n in
                        Label { Text(n.text) } icon: { Image(systemName: "calendar.badge.exclamationmark").foregroundStyle(color(n.severity)) }
                            .font(.callout)
                    }
                }
            }
            if expanded {
                if let segs = a.segments, !segs.isEmpty {
                    HStack(spacing: 10) {
                        ForEach(segs, id: \.self) { s in
                            VStack(spacing: 4) {
                                Text(s.name).font(.caption).foregroundStyle(.secondary)
                                Image(systemName: s.symbol).symbolRenderingMode(.multicolor).font(.title3)
                                Text(s.temp).font(.callout.monospacedDigit())
                                Text(s.condition).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .frame(maxWidth: .infinity)
                            .padding(8).background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: Layout.smallRadius))
                        }
                    }
                }
                HStack(spacing: 10) {
                    ForEach(r.daily ?? [], id: \.self) { d in
                        HStack(spacing: 8) {
                            Image(systemName: d.symbol).symbolRenderingMode(.multicolor)
                            Text(dayLabel(d.date)).frame(width: 74, alignment: .leading)
                            Text("\(d.high)° / \(d.low)°").monospacedDigit()
                            Text("\(d.precipProb)%").foregroundStyle(.blue).font(.caption)
                        }
                        .font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                Text("Humidity \(c.humidity)% · gusts \(c.gust)" + (c.uv.map { " · UV \(Int($0.rounded()))" } ?? "")
                     + " · Source: \(r.provider ?? "weather service")" + (r.location?.source == "device" ? " · your Mac's location" : ""))
                    .font(.caption).foregroundStyle(.secondary)
            }
        } else if let a = r.analysis {
            Text(a.summary).foregroundStyle(.secondary)
        }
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
        severity == "warning" ? .red : severity == "notice" ? .orange : .secondary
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
            report = try await api.get("/weather", query: ["day": day])
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}
