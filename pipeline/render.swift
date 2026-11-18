import Cocoa
import WebKit
let args = CommandLine.arguments
let input = URL(fileURLWithPath: args[1]), output = URL(fileURLWithPath: args[2])
class D: NSObject, WKNavigationDelegate {
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        w.evaluateJavaScript("document.documentElement.scrollHeight") { h, _ in
            print("content height:", h ?? "?", "of 792")
            let c = WKPDFConfiguration()
            c.rect = CGRect(x: 0, y: 0, width: 612, height: 792)
            w.createPDF(configuration: c) { r in
                if case .success(let d) = r { try! d.write(to: output); print("wrote", d.count, "bytes") }
                else { print("failed", r) }
                exit(0)
            }
        }
    }
}
let app = NSApplication.shared
let web = WKWebView(frame: CGRect(x: 0, y: 0, width: 612, height: 792))
let d = D()
web.navigationDelegate = d
web.loadFileURL(input, allowingReadAccessTo: input.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline: .now() + 60) { print("timeout"); exit(1) }
app.run()
