import Foundation
import Vision
import AppKit
for p in CommandLine.arguments.dropFirst() {
  guard let img=NSImage(contentsOfFile:p), let cg=img.cgImage(forProposedRect:nil,context:nil,hints:nil) else { print(p,"|ERR"); continue }
  let r=VNRecognizeTextRequest(); r.recognitionLanguages=["es-MX","es"]; r.recognitionLevel = .accurate
  try? VNImageRequestHandler(cgImage:cg).perform([r])
  let t=(r.results ?? []).compactMap{$0.topCandidates(1).first?.string}.joined(separator:" ¦ ")
  print((p as NSString).lastPathComponent,"|",t)
}
