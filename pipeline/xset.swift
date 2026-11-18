import Cocoa
import WebKit
let a=CommandLine.arguments
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let cfg=WKWebViewConfiguration()
cfg.userContentController.addUserScript(WKUserScript(source:"window.__errs=[];window.addEventListener('error',function(e){window.__errs.push(String(e.message)+' @'+e.lineno)});",injectionTime:.atDocumentStart,forMainFrameOnly:true))
let win=NSWindow(contentRect:CGRect(x:0,y:0,width:1400,height:1000),styleMask:[.borderless],backing:.buffered,defer:false)
let w=WKWebView(frame:CGRect(x:0,y:0,width:1400,height:1000),configuration:cfg); win.contentView=w; win.orderBack(nil)
let steps:[(String,Double)]=[("localStorage.setItem('xpTxOpen','1');1",0.2)]
var i=0
func run(){ if i>=steps.count {exit(0)}; let (js,wait)=steps[i]; i+=1
 w.evaluateJavaScript(js){r,e in if let s=r as? String { print(s.prefix(900)) }; if let e=e {print("ERR step",i,e)}; DispatchQueue.main.asyncAfter(deadline:.now()+wait){run()}}}
class D:NSObject,WKNavigationDelegate{func webView(_ v:WKWebView,didFinish n:WKNavigation!){DispatchQueue.main.asyncAfter(deadline:.now()+1.5){run()}}}
let d=D();w.navigationDelegate=d;let u=URL(fileURLWithPath:a[1]);w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline:.now()+60){print("timeout");exit(2)}
app.run()
