import Cocoa
import PDFKit
let out = CommandLine.arguments[1]
let doc = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[2]))!
let prefix = CommandLine.arguments[3]
for i in 0..<doc.pageCount {
    let p = doc.page(at: i)!
    let b = p.bounds(for: .mediaBox)
    let s: CGFloat = min(1500 / max(b.width, b.height), 2.2)
    let w = Int(b.width * s), h = Int(b.height * s)
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let ctx = NSGraphicsContext(bitmapImageRep: rep)!
    ctx.cgContext.setFillColor(NSColor.white.cgColor); ctx.cgContext.fill(CGRect(x: 0, y: 0, width: w, height: h))
    ctx.cgContext.scaleBy(x: s, y: s)
    p.draw(with: .mediaBox, to: ctx.cgContext)
    try! rep.representation(using: .jpeg, properties: [.compressionFactor: 0.8])!.write(to: URL(fileURLWithPath: "\(out)/\(prefix)_\(i+1).jpg"))
}
print(doc.pageCount)
