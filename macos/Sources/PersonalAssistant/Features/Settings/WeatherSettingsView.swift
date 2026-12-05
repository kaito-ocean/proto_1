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
    @State private var loadError: String?
    @State private var noResults: String?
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
                if let error { ErrorBanner(message: error) { self.error = nil } }
            } else if let loadError {
                ErrorBanner(message: loadError, onRetry: { Task { await load() } })
            } else {
                LoadingState(text: "Loading weather settings…")
            }
        } header: {
            Text("Weather")
        } footer: {
            Text("Forecasts from Open-Meteo (free, no account), with the US National Weather Service as a backup and for severe weather alerts. The assistant only explains the forecast; it never makes weather up.")
                .font(.captionText).foregroundStyle(.secondary)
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
                        if let place = s.manual?.name {
                            IconButton(icon: "xmark.circle", help: "Remove \(place) as the chosen place") {
                                Task { await patch(["manual": .null]) }
                            }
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
                if let noResults { Text(noResults).font(.captionText).foregroundStyle(.secondary) }
                ForEach(results, id: \.self) { p in
                    HStack {
                        Image(systemName: "mappin.and.ellipse").foregroundStyle(.secondary).accessibilityHidden(true)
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
                        .accessibilityLabel("Use \(p.name)")
                    }
                }
            } header: {
                Text("Location")
            } footer: {
                Text("Your Mac's location is used when allowed and known; otherwise the place you choose. Only rounded coordinates (about 1 km) are sent to the weather service.")
                    .font(.captionText).foregroundStyle(.secondary)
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
                    .font(.captionText).foregroundStyle(.secondary)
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
        do { s = try await api?.get("/weather/settings"); loadError = nil }
        catch { loadError = "Couldn’t load the weather settings. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func save() async {
        guard let api, let s else { return }
        struct Body: Encodable { let enabled: Bool; let units: String; let inMorning: Bool; let inEvening: Bool; let calendarWarnings: Bool }
        do {
            self.s = try await api.patch("/weather/settings", Body(enabled: s.enabled, units: s.units, inMorning: s.inMorning,
                                                                    inEvening: s.inEvening, calendarWarnings: s.calendarWarnings))
            error = nil
            events.dataChanged()
        } catch { self.error = "Couldn’t save that change. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func patch(_ body: [String: JSONValue]) async {
        guard let api else { return }
        do { s = try await api.patch("/weather/settings", body); error = nil; events.dataChanged() }
        catch { self.error = "Couldn’t change the location. Try again in a moment. (\(error.localizedDescription))" }
    }

    private func search() async {
        guard let api else { return }
        searching = true
        defer { searching = false }
        do {
            results = try await api.get("/weather/search", query: ["q": query.trimmingCharacters(in: .whitespaces)])
            noResults = results.isEmpty ? "No places found for “\(query)”. Check the spelling or try a nearby city." : nil
            error = nil
        } catch {
            noResults = nil
            self.error = "Couldn’t search for places. Check your internet connection, then search again. (\(error.localizedDescription))"
        }
    }
}
