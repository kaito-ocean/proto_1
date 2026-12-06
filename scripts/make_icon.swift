// Generates macos/Resources/AppIcon.icns. Run: swift scripts/make_icon.swift
import AppKit

let root = URL(fileURLWithPath: CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : ".")
let iconset = root.appendingPathComponent("macos/Resources/AppIcon.iconset")
try? FileManager.default.removeItem(at: iconset)
try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)

func render(_ px: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(px)
    let inset = s * 0.1  // macOS icon grid: artwork sits inside ~80% of the canvas
    let rect = NSRect(x: inset, y: inset, width: s - 2 * inset, height: s - 2 * inset)
    let path = NSBezierPath(roundedRect: rect, xRadius: rect.width * 0.225, yRadius: rect.width * 0.225)
    NSGradient(colors: [NSColor(red: 0.36, green: 0.30, blue: 0.95, alpha: 1),
                        NSColor(red: 0.60, green: 0.25, blue: 0.85, alpha: 1)])!.draw(in: path, angle: -60)
    // A friendly robot head in white: antenna, ears, a rounded face with two eyes and a smile cut out of it.
    let u = rect.width / 100  // drawing units: the artwork rect is 100 × 100
    func r(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
        NSRect(x: rect.minX + x * u, y: rect.minY + y * u, width: w * u, height: h * u)
    }
    NSColor.white.setFill()
    NSBezierPath(roundedRect: r(48, 70, 4, 10), xRadius: 2 * u, yRadius: 2 * u).fill()   // antenna stalk
    NSBezierPath(ovalIn: r(44, 77, 12, 12)).fill()                                       // antenna ball
    NSBezierPath(roundedRect: r(14, 36, 8, 20), xRadius: 3 * u, yRadius: 3 * u).fill()   // left ear
    NSBezierPath(roundedRect: r(78, 36, 8, 20), xRadius: 3 * u, yRadius: 3 * u).fill()   // right ear
    NSBezierPath(roundedRect: r(20, 22, 60, 50), xRadius: 14 * u, yRadius: 14 * u).fill()  // face
    // Eyes and smile in the background colour.
    NSColor(red: 0.45, green: 0.28, blue: 0.92, alpha: 1).setFill()
    NSBezierPath(ovalIn: r(31, 44, 13, 13)).fill()
    NSBezierPath(ovalIn: r(56, 44, 13, 13)).fill()
    let smile = NSBezierPath()
    smile.lineWidth = 4.5 * u
    smile.lineCapStyle = .round
    smile.move(to: NSPoint(x: rect.minX + 38 * u, y: rect.minY + 34 * u))
    smile.curve(to: NSPoint(x: rect.minX + 62 * u, y: rect.minY + 34 * u),
                controlPoint1: NSPoint(x: rect.minX + 44 * u, y: rect.minY + 28 * u),
                controlPoint2: NSPoint(x: rect.minX + 56 * u, y: rect.minY + 28 * u))
    NSColor(red: 0.45, green: 0.28, blue: 0.92, alpha: 1).setStroke()
    smile.stroke()
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

for base in [16, 32, 128, 256, 512] {
    try render(base).write(to: iconset.appendingPathComponent("icon_\(base)x\(base).png"))
    try render(base * 2).write(to: iconset.appendingPathComponent("icon_\(base)x\(base)@2x.png"))
}
print("Wrote \(iconset.path)")
