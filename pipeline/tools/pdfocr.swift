// Render every page of each PDF and read its text with Apple's on-device recognition
// (printed text and handwriting, Spanish first). Prints "=== file" then "--- page N ---" blocks. A page the recognition fails on is
// said on stderr ("page N: <the error>") and the exit code is 1: a failure is never a page with no text.
// Build:  swiftc -O pdfocr.swift -o pdfocr      Run:  ./pdfocr a.pdf b.pdf
import Foundation
import PDFKit
import Vision
import AppKit

var failed = false
for path in CommandLine.arguments.dropFirst() {
    print("=== \((path as NSString).lastPathComponent)")
    guard let doc = PDFDocument(url: URL(fileURLWithPath: path)) else { print("could not open"); continue }
    for i in 0..<doc.pageCount {
        guard let page = doc.page(at: i) else { continue }
        let box = page.bounds(for: .mediaBox)
        let scale: CGFloat = max(1, 2400 / max(box.width, box.height))
        let w = Int(box.width * scale), h = Int(box.height * scale)
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { continue }
        ctx.setFillColor(NSColor.white.cgColor); ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ctx.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: ctx)
        guard let img = ctx.makeImage() else { continue }
        let req = VNRecognizeTextRequest()
        req.recognitionLanguages = ["es-MX", "es", "en-US"]; req.recognitionLevel = .accurate; req.usesLanguageCorrection = true
        do { try VNImageRequestHandler(cgImage: img).perform([req]) }
        catch { FileHandle.standardError.write("page \(i + 1): \(error)\n".data(using: .utf8)!); failed = true }
        print("--- page \(i + 1) ---")
        for r in req.results ?? [] { if let s = r.topCandidates(1).first?.string { print(s) } }
    }
}
exit(failed ? 1 : 0)
