import Foundation
import PDFKit
for path in CommandLine.arguments.dropFirst() {
    print("=== \(path) ===")
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else { print("could not open"); continue }
    for i in 0..<doc.pageCount {
        print("--- page \(i+1) ---")
        print(doc.page(at: i)?.string ?? "[no text layer]")
    }
}
