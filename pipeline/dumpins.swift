import Cocoa
import WebKit
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let w=WKWebView(frame:CGRect(x:0,y:0,width:1400,height:1000))
class D:NSObject,WKNavigationDelegate{func webView(_ v:WKWebView,didFinish n:WKNavigation!){DispatchQueue.main.asyncAfter(deadline:.now()+1.2){v.evaluateJavaScript("location.hash='insights';0"){_,_ in DispatchQueue.main.asyncAfter(deadline:.now()+1.5){v.evaluateJavaScript("[].map.call(document.querySelectorAll('.ins'),function(a){return a.querySelector('h3').textContent+' || '+a.querySelector('.why').textContent+' || '+a.querySelector('.ask').textContent}).join('\\n\\n')+'\\n\\n'+document.getElementById('nullTxt').textContent"){r,_ in print(r ?? "");exit(0)}}}}}}
let d=D();w.navigationDelegate=d;let u=URL(fileURLWithPath:CommandLine.arguments[1]);w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent());app.run()
