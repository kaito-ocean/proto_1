import AppKit
import SwiftUI

/// Motion that respects System Settings › Accessibility › Display › Reduce motion: with it on, slides, springs and
/// bounces become a short fade, and repeating pulses stop. Use these instead of bare animations (DESIGN_SYSTEM.md).
enum Motion {
    /// The system setting. Views can read `\.accessibilityReduceMotion` instead; this is for stores and helpers.
    static var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    /// `animation`, or a short fade when Reduce Motion is on.
    static func or(_ animation: Animation) -> Animation { reduced ? .easeInOut(duration: 0.15) : animation }
}

extension AnyTransition {
    /// Slides in from `edge` and fades; only fades when Reduce Motion is on.
    static func slideIn(from edge: Edge) -> AnyTransition {
        Motion.reduced ? .opacity : .move(edge: edge).combined(with: .opacity)
    }

    /// Grows in and fades; only fades when Reduce Motion is on.
    static var pop: AnyTransition { Motion.reduced ? .opacity : .scale.combined(with: .opacity) }
}
