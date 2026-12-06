// proto_1-helper: small local tools the Python backend can't do well on its own.
//   proto_1-helper ocr <file>     Text from an image or a (scanned) PDF with Apple's Vision framework.
//                                Prints JSON: [{"page": 1, "text": "..."}, ...]. Runs fully on this Mac.
import AppKit
import Foundation
import PDFKit
import Vision

func recognize(_ image: CGImage) throws -> String {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    return lines.joined(separator: "\n")
}

func pdfPageImage(_ page: PDFPage, scale: CGFloat = 2.5) -> CGImage? {
    let box = page.bounds(for: .mediaBox)
    let size = NSSize(width: box.width * scale, height: box.height * scale)
    let img = page.thumbnail(of: size, for: .mediaBox)
    var rect = NSRect(origin: .zero, size: img.size)
    return img.cgImage(forProposedRect: &rect, context: nil, hints: nil)
}

func ocr(_ path: String, pages: Set<Int>?) throws -> [[String: Any]] {
    let url = URL(fileURLWithPath: path)
    if url.pathExtension.lowercased() == "pdf" {
        guard let doc = PDFDocument(url: url) else { throw NSError(domain: "ocr", code: 1) }
        var out: [[String: Any]] = []
        for i in 0..<doc.pageCount where pages == nil || pages!.contains(i + 1) {
            guard let page = doc.page(at: i), let cg = pdfPageImage(page) else { continue }
            out.append(["page": i + 1, "text": try recognize(cg)])
        }
        return out
    }
    guard let image = NSImage(contentsOf: url) else { throw NSError(domain: "ocr", code: 2) }
    var rect = NSRect(origin: .zero, size: image.size)
    guard let cg = image.cgImage(forProposedRect: &rect, context: nil, hints: nil) else {
        throw NSError(domain: "ocr", code: 3)
    }
    return [["page": 1, "text": try recognize(cg)]]
}

let args = CommandLine.arguments
guard args.count >= 3, args[1] == "ocr" else {
    FileHandle.standardError.write("usage: proto_1-helper ocr <file> [page,page,...]\n".data(using: .utf8)!)
    exit(64)
}
do {
    let pages = args.count > 3 ? Set(args[3].split(separator: ",").compactMap { Int($0) }) : nil
    let result = try ocr(args[2], pages: pages)
    let data = try JSONSerialization.data(withJSONObject: result)
    FileHandle.standardOutput.write(data)
} catch {
    FileHandle.standardError.write("ocr failed: \(error)\n".data(using: .utf8)!)
    exit(1)
}
