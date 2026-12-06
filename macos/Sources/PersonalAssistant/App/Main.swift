import AppKit
import SwiftUI

/// The app's entry point. `proto_1 --render-openui <request.json> <out.png>` draws one interactive reply (an OpenUI
/// tree from the backend) to a PNG and exits, without opening a window: the backend uses it for Telegram pictures,
/// so they look exactly like the app. Anything else starts the app normally.
@main
enum Main {
    static func main() {
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--render-openui"), args.count > i + 2 {
            let code = MainActor.assumeIsolated {
                OpenUIPicture.run(request: URL(fileURLWithPath: args[i + 1]), output: URL(fileURLWithPath: args[i + 2]))
            }
            exit(code)
        }
        PersonalAssistantApp.main()
    }
}

@MainActor
enum OpenUIPicture {
    struct Request: Decodable {
        var tree: OpenUINode
        var title: String?
        var timezone: String?
        var weekStart: String?
        var dateFormat: String?
        var dark: Bool?
        var width: Double?
    }

    /// 0 = written, 1 = bad request, 2 = couldn't draw.
    static func run(request: URL, output: URL) -> Int32 {
        guard let data = try? Data(contentsOf: request),
              let r = try? APIClient.decoder.decode(Request.self, from: data) else { return 1 }
        if let tz = r.timezone {
            AppTime.apply(timeZone: tz, weekStart: r.weekStart ?? "monday", dateFormat: r.dateFormat ?? "MDY")
        }
        guard let png = render(r) else { return 2 }
        do { try png.write(to: output) } catch { return 2 }
        return 0
    }

    static func render(_ r: Request) -> Data? {
        let scheme: ColorScheme = r.dark == false ? .light : .dark
        let view = VStack(alignment: .leading, spacing: Space.md) {
            if let title = r.title {
                HStack(spacing: Space.sm) {
                    Image(systemName: "sparkles").foregroundStyle(Theme.accent)
                    Text(title).font(.cardTitle)
                }
            }
            OpenUINodeView(node: r.tree)
            Text("proto_1").font(.caption2).foregroundStyle(.tertiary)
        }
        .environment(\.openUIPicture, true)
        .environment(DataEvents())
        .environment(\.calendar, AppTime.calendar)
        .environment(\.timeZone, AppTime.timeZone)
        .frame(width: r.width ?? 560, alignment: .leading)
        .padding(Space.lg)
        .background(Theme.background)
        .environment(\.colorScheme, scheme)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 2
        guard let image = renderer.nsImage, let tiff = image.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.representation(using: .png, properties: [:])
    }
}
