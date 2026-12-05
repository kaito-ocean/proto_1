import SwiftUI

/// Settings → Weather: on/off, units, where (your Mac's location or a place you choose), and where it appears.
struct WeatherSettingsSection: View {
    @Environment(\.api) private var api
    @Environment(DataEvents.self) private var events
    @State private var s: WeatherSettings?
    @State private var query = ""
    @State private var results: [WeatherPlace] = []
    @State private var searching = false
    @State private var error: String?
    @State private var locationStatus = WeatherLocation.shared.statusText

    var body: some View {
        Section {
            if let s {
                Toggle("Weather Intelligence", isOn: bind(\.enabled))
                if s.enabled {
                    Picker("Units", selection: bind(\.units)) {
                        Text("°F, mph").tag("imperial")
                        Text("°C, km/h").tag("metric")
                    }
                    .pickerStyle(.segmented)
                }
            } else {
                ProgressView()
            }
            if let error { ErrorBanner(message: error) { self.error = nil } }
        } header: {
            Text("Weather")
        } footer: {
            Text("Forecasts from Open-Meteo (free, no account), with the US National Weather Service as a backup and for severe weather alerts. The assistant only explains the forecast; it never makes weather up.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .task { await load() }

        if let s, s.enabled {
            Section {
                Toggle("Use my Mac's location", isOn: Binding(get: { s.useDeviceLocation }, set: { on in
                    Task {
                        await patch(["use_device_location": .bool(on)])
                        if on { await WeatherLocation.shared.refreshIfWanted() }
                        locationStatus = WeatherLocation.shared.statusText
                    }
                }))
                if s.useDeviceLocation {
                    LabeledContent("Location access", value: locationStatus)
                    LabeledContent("Mac's location", value: s.device?.name ?? "Not known yet")
                }
                LabeledContent("Chosen place") {
                    HStack {
                        Text(s.manual?.name ?? "None").foregroundStyle(s.manual == nil ? .secondary : .primary)
                        if s.manual != nil {
                            Button { Task { await patch(["manual": .null]) } } label: { Image(systemName: "xmark.circle.fill") }
                                .buttonStyle(.borderless).foregroundStyle(.secondary).help("Remove").accessibilityLabel("Remove the chosen place")
                        }
                    }
                }
                HStack {
                    TextField("Search a city", text: $query, prompt: Text("e.g. Denver"))
                        .labelsHidden().textFieldStyle(.roundedBorder)
                        .onSubmit { Task { await search() } }
                    Button(searching ? "Searching…" : "Search") { Task { await search() } }
                        .disabled(query.trimmingCharacters(in: .whitespaces).count < 2 || searching)
                }
                ForEach(results, id: \.self) { p in
                    HStack {
                        Image(systemName: "mappin.and.ellipse").foregroundStyle(.secondary)
                        Text(p.name)
                        Spacer()
                        Button("Use") {
                            Task {
                                await patch(["manual": .object(["name": .string(p.name),
                                                                "latitude": .double(p.latitude),
                                                                "longitude": .double(p.longitude)])])
                                results = []
                                query = ""
                            }
                        }
                    }
                }
            } header: {
                Text("Location")
            } footer: {
                Text("Your Mac's location is used when allowed and known; otherwise the place you choose. Only rounded coordinates (about 1 km) are sent to the weather service.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section {
                Toggle("Weather Today in the morning briefing", isOn: bind(\.inMorning))
                Toggle("Tomorrow's Weather in the evening review", isOn: bind(\.inEvening))
                Toggle("Warn me about weather for my plans", isOn: bind(\.calendarWarnings))
                    .help("Clearly outdoor events (runs, hikes, games outside…) and travel to events with a location.")
            } header: {
                Text("Where it appears")
            } footer: {
                Text("The dashboard always shows the weather while it's on. Briefing times are in Daily Assistant & Check-ins.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func bind<T>(_ kp: WritableKeyPath<WeatherSettings, T>) -> Binding<T> where T: Encodable {
        Binding(get: { s![keyPath: kp] }, set: { v in
            s?[keyPath: kp] = v
            Task { await save() }
        })
    }

    private func load() async {
        do { s = try await api?.get("/weather/settings") } catch { self.error = error.localizedDescription }
    }

    private func save() async {
        guard let api, let s else { return }
        struct Body: Encodable { let enabled: Bool; let units: String; let inMorning: Bool; let inEvening: Bool; let calendarWarnings: Bool }
        do {
            self.s = try await api.patch("/weather/settings", Body(enabled: s.enabled, units: s.units, inMorning: s.inMorning,
                                                                    inEvening: s.inEvening, calendarWarnings: s.calendarWarnings))
            error = nil
            events.dataChanged()
        } catch { self.error = error.localizedDescription }
    }

    private func patch(_ body: [String: JSONValue]) async {
        guard let api else { return }
        do { s = try await api.patch("/weather/settings", body); error = nil; events.dataChanged() }
        catch { self.error = error.localizedDescription }
    }

    private func search() async {
        guard let api else { return }
        searching = true
        defer { searching = false }
        do {
            results = try await api.get("/weather/search", query: ["q": query.trimmingCharacters(in: .whitespaces)])
            if results.isEmpty { error = "No places found for “\(query)”." } else { error = nil }
        } catch { self.error = error.localizedDescription }
    }
}
