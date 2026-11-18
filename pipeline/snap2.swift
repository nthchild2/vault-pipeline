import Cocoa
import WebKit
let a = CommandLine.arguments
let width = CGFloat(Double(a[2])!)
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let w = WKWebView(frame: CGRect(x: 0, y: 0, width: width, height: 900))
w.appearance = NSAppearance(named: .aqua)
let specs = Array(a[4...]) // anchor:height
class D: NSObject, WKNavigationDelegate {
  func webView(_ v: WKWebView, didFinish n: WKNavigation!) {
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
      let js = "JSON.stringify(Object.fromEntries(['overview','followup','labs','body','timeline','studies','history','sources'].map(i=>[i,document.getElementById(i).getBoundingClientRect().top+scrollY])).valueOf())+'|'+document.documentElement.scrollHeight+'|'+document.documentElement.scrollWidth"
      v.evaluateJavaScript(js) { r, _ in
        let parts = (r as! String).split(separator: "|").map(String.init)
        print(parts[0], parts[1], parts[2])
        let tops = try! JSONSerialization.jsonObject(with: Data(parts[0].utf8)) as! [String: Double]
        v.setFrameSize(NSSize(width: width, height: CGFloat(Double(parts[1])!)))
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
          func go(_ i: Int) {
            if i >= specs.count { exit(0) }
            let s = specs[i].split(separator: ":").map(String.init)
            let c = WKSnapshotConfiguration(); c.rect = CGRect(x: 0, y: tops[s[0]]! - 6, width: width, height: CGFloat(Double(s[1])!))
            c.snapshotWidth = NSNumber(value: Double(width))
            v.takeSnapshot(with: c) { img, _ in
              let b = NSBitmapImageRep(data: img!.tiffRepresentation!)!
              try! b.representation(using: .jpeg, properties: [.compressionFactor: 0.82])!.write(to: URL(fileURLWithPath: a[3] + "/s_" + s[0] + ".jpg"))
              go(i + 1)
            }
          }
          go(0)
        }
      }
    }
  }
}
let d = D(); w.navigationDelegate = d
let u = URL(fileURLWithPath: a[1]); w.loadFileURL(u, allowingReadAccessTo: u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline: .now() + 40) { exit(2) }
app.run()
