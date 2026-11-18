import Cocoa
import WebKit
let a = CommandLine.arguments
let width = CGFloat(Double(a[2])!), dark = a[3] == "dark"
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let w = WKWebView(frame: CGRect(x: 0, y: 0, width: width, height: 900))
w.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
class D: NSObject, WKNavigationDelegate {
  func webView(_ v: WKWebView, didFinish n: WKNavigation!) {
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
      let js = "JSON.stringify({h:document.documentElement.scrollHeight,sw:document.documentElement.scrollWidth,iw:innerWidth,charts:document.querySelectorAll('.chart svg').length,vit:document.querySelectorAll('.vital').length,fu:document.querySelectorAll('.fu').length,tl:document.querySelectorAll('.tl-item').length,err:window.__err||null})"
      v.evaluateJavaScript(js) { r, e in
        print(r ?? "nil", e ?? "")
        let info = (r as? String).flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] }
        let h = CGFloat((info?["h"] as? Double) ?? 3000)
        v.setFrameSize(NSSize(width: width, height: h))
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
          let c = WKSnapshotConfiguration(); c.rect = CGRect(x: 0, y: 0, width: width, height: h)
          v.takeSnapshot(with: c) { img, _ in
            guard let img = img, let t = img.tiffRepresentation, let b = NSBitmapImageRep(data: t) else { exit(1) }
            try! b.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: a[4]))
            exit(0)
          }
        }
      }
    }
  }
}
let d = D(); w.navigationDelegate = d
let u = URL(fileURLWithPath: a[1]); w.loadFileURL(u, allowingReadAccessTo: u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline: .now() + 40) { exit(2) }
app.run()
