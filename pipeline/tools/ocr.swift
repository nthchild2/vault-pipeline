import Foundation
import Vision
import AppKit
// The text Apple's text recognition reads in each picture given, Spanish first: "<name> | <its lines joined by ' ¦ '>". A file that can't
// be opened as a picture is "<path> |ERR", and one the recognition fails on is "<path> |ERR <the error>": a failure is never no text.
for p in CommandLine.arguments.dropFirst() {
  guard let img=NSImage(contentsOfFile:p), let cg=img.cgImage(forProposedRect:nil,context:nil,hints:nil) else { print(p,"|ERR"); continue }
  let r=VNRecognizeTextRequest(); r.recognitionLanguages=["es-MX","es"]; r.recognitionLevel = .accurate
  do { try VNImageRequestHandler(cgImage:cg).perform([r]) }
  catch { print(p,"|ERR",String(describing:error).split(whereSeparator:\.isNewline).joined(separator:" ")); continue }
  let t=(r.results ?? []).compactMap{$0.topCandidates(1).first?.string}.joined(separator:" ¦ ")
  print((p as NSString).lastPathComponent,"|",t)
}
