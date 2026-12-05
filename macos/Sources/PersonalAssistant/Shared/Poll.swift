import AppKit

/// Waiting between checks of live state (Agent status, the AI's status…). In the background the app checks five
/// times less often (at most once a minute), so an open page doesn't keep the Mac and the backend busy.
enum Poll {
    @MainActor
    static func wait(_ seconds: Double) async {
        let s = NSApp?.isActive == false ? min(seconds * 5, 60) : seconds
        try? await Task.sleep(for: .seconds(s))
    }
}

extension Equatable {
    /// Assigns only when the value changed, so a check that finds nothing new doesn't redraw the page.
    static func update(_ target: inout Self, _ value: Self) {
        if target != value { target = value }
    }
}
