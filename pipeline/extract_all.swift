import Foundation
import PDFKit
let out = CommandLine.arguments[1]
for path in CommandLine.arguments.dropFirst(2) {
    let name = URL(fileURLWithPath: path).lastPathComponent
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else { print("OPENFAIL\t\(name)"); continue }
    var text = ""
    for i in 0..<doc.pageCount { text += "--- page \(i+1) ---\n" + (doc.page(at: i)?.string ?? "") + "\n" }
    try? text.write(toFile: out + "/" + name + ".txt", atomically: true, encoding: .utf8)
    let chars = text.filter { !$0.isWhitespace }.count
    print("\(doc.pageCount)p\t\(chars)c\t\(name)")
}
