import AppKit
import SwiftUI

/// Motion that respects System Settings › Accessibility › Display › Reduce motion: with it on, slides, springs and
/// bounces become a short fade, and repeating pulses stop. Use these instead of bare animations (DESIGN_SYSTEM.md).
enum Motion {
    /// The system setting. Views can read `\.accessibilityReduceMotion` instead; this is for stores and helpers.
    static var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    /// `animation`, or a short fade when Reduce Motion is on.
    static func or(_ animation: Animation) -> Animation { reduced ? .easeInOut(duration: 0.15) : animation }

    /// Press feedback: fast ease-out, so the control answers the moment it's pressed (not on release).
    static let press: Animation = .easeOut(duration: 0.12)
    /// A click that ticks or toggles something: a critically-damped-ish spring, no wobble. Bounce is kept for
    /// motion the user threw (drags), which the app doesn't have.
    static let toggle: Animation = .spring(response: 0.3, dampingFraction: 0.85)
}

/// `.buttonStyle(.press)`: a plain button (label drawn as-is) that shrinks slightly and dims while held, so custom
/// controls — icon buttons, tiles, checkboxes, cards — respond on mouse-down like native ones. With Reduce Motion
/// on it only dims. Use instead of `.plain` for anything clickable.
struct PressButtonStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        let pressed = configuration.isPressed && isEnabled
        configuration.label
            .scaleEffect(pressed && !reduceMotion ? 0.97 : 1)
            .opacity(pressed ? 0.8 : 1)
            .animation(Motion.press, value: pressed)
    }
}

extension ButtonStyle where Self == PressButtonStyle {
    static var press: PressButtonStyle { PressButtonStyle() }
}

extension AnyTransition {
    /// Slides in from `edge` and fades; only fades when Reduce Motion is on.
    static func slideIn(from edge: Edge) -> AnyTransition {
        Motion.reduced ? .opacity : .move(edge: edge).combined(with: .opacity)
    }

    /// Grows in from 90 % (never from nothing) and fades; only fades when Reduce Motion is on.
    static var pop: AnyTransition { Motion.reduced ? .opacity : .scale(scale: 0.9).combined(with: .opacity) }
}
