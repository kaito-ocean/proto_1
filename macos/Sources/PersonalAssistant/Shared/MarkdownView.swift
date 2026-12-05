import AppKit
import SwiftUI

/// Renders the Markdown the AI produces: headings, paragraphs, bullet/numbered lists,
/// quotes, fenced code blocks (with copy), tables (as a grid), and inline styles
/// (bold, italic, `code`, links) via Foundation's built-in inline Markdown parser.
/// Equatable, so a parent redrawing (e.g. while a reply streams in) doesn't parse unchanged text again.
struct MarkdownView: View, Equatable {
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: Space.sm) {
            ForEach(Array(MarkdownBlock.parse(text).enumerated()), id: \.offset) { _, block in
                blockView(block)
            }
        }
        .textSelection(.enabled)
    }

    @ViewBuilder private func blockView(_ block: MarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let s):
            Text(inline(s)).font(level == 1 ? .title2.bold() : level == 2 ? .title3.bold() : .headline)
                .padding(.top, Space.xs)
        case .paragraph(let s):
            Text(inline(s)).fixedSize(horizontal: false, vertical: true)
        case .list(let items):
            VStack(alignment: .leading, spacing: Space.xs) {
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                    HStack(alignment: .firstTextBaseline, spacing: Space.sm) {
                        Text(item.marker).foregroundStyle(.secondary).monospacedDigit()
                        Text(inline(item.text)).fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.leading, CGFloat(item.indent) * 16)
                }
            }
        case .quote(let s):
            Text(inline(s)).foregroundStyle(.secondary)
                .padding(.leading, Space.md)
                .overlay(alignment: .leading) { Rectangle().fill(.tertiary).frame(width: 3) }
        case .code(let lang, let code):
            CodeBlock(language: lang, code: code)
        case .table(let raw):
            if let t = MarkdownTable(raw) { TableView(table: t, inline: inline) }
            else { ScrollView(.horizontal) { Text(raw).font(.callout.monospaced()) } }
        case .rule:
            Divider()
        }
    }

    private func inline(_ s: String) -> AttributedString {
        (try? AttributedString(markdown: s, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
            ?? AttributedString(s)
    }
}

private struct CodeBlock: View {
    let language: String
    let code: String
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(language.isEmpty ? "code" : language).font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button(copied ? "Copied" : "Copy") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(code, forType: .string)
                    copied = true
                }
                .buttonStyle(.borderless).font(.caption)
            }
            .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
            Divider()
            ScrollView(.horizontal) {
                Text(code).font(.callout.monospaced()).padding(Space.md)
            }
        }
        .background(.black.opacity(0.18), in: RoundedRectangle(cornerRadius: Radius.md))
        .overlay(RoundedRectangle(cornerRadius: Radius.md).strokeBorder(.separator.opacity(0.5)))
    }
}

enum MarkdownBlock: Equatable {
    struct ListItem: Equatable { var marker: String; var text: String; var indent: Int }
    case heading(Int, String)
    case paragraph(String)
    case list([ListItem])
    case quote(String)
    case code(String, String)
    case table(String)
    case rule

    static func parse(_ text: String) -> [MarkdownBlock] {
        var blocks: [MarkdownBlock] = []
        var paragraph: [String] = []
        var listItems: [ListItem] = []
        var quote: [String] = []
        var table: [String] = []
        var code: (lang: String, lines: [String])?

        func flush() {
            if !paragraph.isEmpty { blocks.append(.paragraph(paragraph.joined(separator: "\n"))); paragraph = [] }
            if !listItems.isEmpty { blocks.append(.list(listItems)); listItems = [] }
            if !quote.isEmpty { blocks.append(.quote(quote.joined(separator: "\n"))); quote = [] }
            if !table.isEmpty { blocks.append(.table(table.joined(separator: "\n"))); table = [] }
        }

        for rawLine in text.components(separatedBy: "\n") {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            if var c = code {
                if line.hasPrefix("```") {
                    blocks.append(.code(c.lang, c.lines.joined(separator: "\n")))
                    code = nil
                } else {
                    c.lines.append(rawLine)
                    code = c
                }
                continue
            }
            if line.hasPrefix("```") {
                flush()
                code = (String(line.dropFirst(3)).trimmingCharacters(in: .whitespaces), [])
                continue
            }
            if line.isEmpty { flush(); continue }
            if line == "---" || line == "***" { flush(); blocks.append(.rule); continue }
            if let level = headingLevel(line) {
                flush()
                blocks.append(.heading(level, String(line.dropFirst(level)).trimmingCharacters(in: .whitespaces)))
                continue
            }
            if line.hasPrefix("|") { table.append(line); continue }
            if line.hasPrefix(">") {
                quote.append(String(line.dropFirst()).trimmingCharacters(in: .whitespaces))
                continue
            }
            if let item = listItem(rawLine) {
                if !paragraph.isEmpty { flush() }
                listItems.append(item)
                continue
            }
            if !listItems.isEmpty, rawLine.hasPrefix("  ") {  // continuation of a list item
                listItems[listItems.count - 1].text += " " + line
                continue
            }
            if !listItems.isEmpty || !table.isEmpty || !quote.isEmpty { flush() }
            paragraph.append(line)
        }
        if let c = code { blocks.append(.code(c.lang, c.lines.joined(separator: "\n"))) }  // unclosed while streaming
        flush()
        return blocks
    }

    private static func headingLevel(_ line: String) -> Int? {
        let hashes = line.prefix { $0 == "#" }.count
        guard (1...6).contains(hashes), line.dropFirst(hashes).first == " " else { return nil }
        return hashes
    }

    private static func listItem(_ raw: String) -> ListItem? {
        let indent = raw.prefix { $0 == " " }.count / 2
        let line = raw.trimmingCharacters(in: .whitespaces)
        for bullet in ["- ", "* ", "+ "] where line.hasPrefix(bullet) {
            var rest = String(line.dropFirst(2))
            var marker = "•"
            if rest.hasPrefix("[ ] ") { marker = "☐"; rest.removeFirst(4) }
            if rest.hasPrefix("[x] ") || rest.hasPrefix("[X] ") { marker = "☑"; rest.removeFirst(4) }
            return ListItem(marker: marker, text: rest, indent: indent)
        }
        let digits = line.prefix { $0.isNumber }
        if !digits.isEmpty, line.dropFirst(digits.count).hasPrefix(". ") {
            return ListItem(marker: "\(digits).", text: String(line.dropFirst(digits.count + 2)), indent: indent)
        }
        return nil
    }
}

/// A Markdown table split into header and rows ("| a | b |" lines, separator line skipped).
struct MarkdownTable: Equatable {
    var header: [String]
    var rows: [[String]]

    init?(_ raw: String) {
        let lines = raw.components(separatedBy: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        func cells(_ line: String) -> [String] {
            var l = line
            if l.hasPrefix("|") { l.removeFirst() }
            if l.hasSuffix("|") { l.removeLast() }
            return l.components(separatedBy: "|").map { $0.trimmingCharacters(in: .whitespaces) }
        }
        let isSeparator: (String) -> Bool = { line in
            !cells(line).isEmpty && cells(line).allSatisfy { c in !c.isEmpty && c.allSatisfy { "-: ".contains($0) } }
        }
        guard lines.count >= 2 else { return nil }
        header = cells(lines[0])
        rows = lines.dropFirst().filter { !isSeparator($0) }.map(cells)
        let width = header.count
        guard width > 0 else { return nil }
        rows = rows.map { r in r.count >= width ? Array(r.prefix(width)) : r + Array(repeating: "", count: width - r.count) }
    }
}

/// Tables as a real grid: bold header, row lines, wrapped cells, sideways scrolling only when very wide.
private struct TableView: View {
    let table: MarkdownTable
    let inline: (String) -> AttributedString

    var body: some View {
        ScrollView(.horizontal, showsIndicators: true) {
            Grid(alignment: .leading, horizontalSpacing: 0, verticalSpacing: 0) {
                GridRow {
                    ForEach(Array(table.header.enumerated()), id: \.offset) { _, h in
                        cell(h).font(.callout.weight(.semibold))
                    }
                }
                .background(Color.secondary.opacity(0.14))
                ForEach(Array(table.rows.enumerated()), id: \.offset) { i, row in
                    Divider().gridCellUnsizedAxes(.horizontal)
                    GridRow {
                        ForEach(Array(row.enumerated()), id: \.offset) { _, c in cell(c).font(.callout) }
                    }
                    .background(i % 2 == 1 ? Color.secondary.opacity(0.05) : .clear)
                }
            }
            .overlay(RoundedRectangle(cornerRadius: Radius.md).strokeBorder(Theme.line))
            .clipShape(RoundedRectangle(cornerRadius: Radius.md))
        }
    }

    private func cell(_ s: String) -> some View {
        Text(inline(s))
            .frame(minWidth: 40, maxWidth: 260, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, Space.md).padding(.vertical, Space.sm)
    }
}
