import Foundation
import PDFKit
for path in CommandLine.arguments.dropFirst() {
    let name = URL(fileURLWithPath: path).lastPathComponent
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else { continue }
    var vals:[String] = []
    for i in 0..<doc.pageCount { for a in doc.page(at: i)!.annotations {
        if let v = a.widgetStringValue, !v.trimmingCharacters(in: .whitespaces).isEmpty {
            vals.append((a.fieldName ?? "?").prefix(40) + "=" + v)
        }
    } }
    print("##### \(name) fields=\(vals.count)")
    print(vals.joined(separator: "\n"))
}
