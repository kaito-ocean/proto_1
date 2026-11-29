import CoreLocation
import Foundation

/// Gives the backend the Mac's approximate location for weather, when you allow it (Settings → Weather).
/// Asks macOS once; afterwards refreshes on launch and every 3 hours. Rounded to ~1 km before it's sent.
@MainActor
final class WeatherLocation: NSObject, CLLocationManagerDelegate {
    static let shared = WeatherLocation()

    private let manager = CLLocationManager()
    private var api: APIClient?
    private var timer: Timer?
    private(set) var status: CLAuthorizationStatus = .notDetermined

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyKilometer
        status = manager.authorizationStatus
    }

    /// Called when the backend is ready.
    func start(api: APIClient) {
        self.api = api
        Task { await refreshIfWanted() }
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 3 * 3600, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.refreshIfWanted() }
        }
    }

    /// Ask now (e.g. after turning "Use my Mac's location" on in Settings).
    func refreshIfWanted() async {
        guard let api else { return }
        struct S: Decodable { let enabled: Bool; let useDeviceLocation: Bool }
        guard let s: S = try? await api.get("/weather/settings"), s.enabled, s.useDeviceLocation else { return }
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .authorized, .authorizedAlways: manager.requestLocation()
        default: break  // denied or restricted: the manual location is used
        }
    }

    var statusText: String {
        switch manager.authorizationStatus {
        case .authorized, .authorizedAlways: "Allowed"
        case .denied: "Not allowed (change in System Settings → Privacy & Security → Location Services)"
        case .restricted: "Not available on this Mac"
        default: "Not asked yet"
        }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let s = manager.authorizationStatus
        Task { @MainActor in
            self.status = s
            if s == .authorized || s == .authorizedAlways { self.manager.requestLocation() }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let loc = locations.last else { return }
        Task { @MainActor in await self.send(loc) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}

    private func send(_ loc: CLLocation) async {
        guard let api else { return }
        var name: String?
        if let p = try? await CLGeocoder().reverseGeocodeLocation(loc).first {
            name = [p.locality, p.administrativeArea].compactMap { $0 }.joined(separator: ", ")
        }
        struct Body: Encodable { let latitude: Double; let longitude: Double; let name: String? }
        let rounded = Body(latitude: (loc.coordinate.latitude * 100).rounded() / 100,
                           longitude: (loc.coordinate.longitude * 100).rounded() / 100,
                           name: (name?.isEmpty ?? true) ? nil : name)
        let _: JSONValueDecodable? = try? await api.put("/weather/device-location", rounded)
    }
}

/// Accepts any JSON reply we don't need to read.
struct JSONValueDecodable: Decodable { init(from decoder: Decoder) throws {} }
