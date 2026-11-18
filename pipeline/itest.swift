import Cocoa
import WebKit
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let w = WKWebView(frame: CGRect(x: 0, y: 0, width: 1280, height: 900))
class D: NSObject, WKNavigationDelegate {
  func webView(_ v: WKWebView, didFinish n: WKNavigation!) {
    let js = """
    (function(){var o={};var q=function(s){return document.querySelectorAll(s)};
    o.all=q('#labcharts .chart').length;
    document.querySelector('[data-g="Liver"]').click(); o.liver=q('#labcharts .chart').length;
    document.querySelector('[data-g="All"]').click();
    document.getElementById('onlyflag').click(); o.flagged=q('#labcharts .chart').length; o.flaggedNames=[].map.call(q('#labcharts .chart h3'),function(e){return e.textContent}).join(', ');
    document.getElementById('onlyflag').click(); o.back=q('#labcharts .chart').length;
    document.getElementById('tbtn').click(); o.tableShown=!document.getElementById('matrix').hidden; o.rows=q('#matrix tbody tr').length;
    var h=document.querySelector('#labcharts .hit'),r=h.getBoundingClientRect();
    h.dispatchEvent(new PointerEvent('pointermove',{clientX:r.right-20,clientY:r.top+30,bubbles:true}));
    o.tip=document.getElementById('tip').hidden?'hidden':document.getElementById('tip').textContent;
    o.spo2=JSON.parse(document.getElementById('health-data').textContent).wear.spo2.slice(-2);
    return JSON.stringify(o)})()
    """
    v.evaluateJavaScript(js) { r, e in print(r ?? "nil", e ?? ""); exit(0) }
  }
}
let d = D(); w.navigationDelegate = d
let u = URL(fileURLWithPath: CommandLine.arguments[1]); w.loadFileURL(u, allowingReadAccessTo: u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline: .now() + 30) { exit(2) }
app.run()
