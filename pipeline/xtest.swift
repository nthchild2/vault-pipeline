import Cocoa
import WebKit
let a=CommandLine.arguments
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let cfg=WKWebViewConfiguration()
cfg.userContentController.addUserScript(WKUserScript(source:"window.__errs=[];window.addEventListener('error',function(e){window.__errs.push(String(e.message)+' @'+e.lineno)});",injectionTime:.atDocumentStart,forMainFrameOnly:true))
let win=NSWindow(contentRect:CGRect(x:0,y:0,width:1400,height:1000),styleMask:[.borderless],backing:.buffered,defer:false)
let w=WKWebView(frame:CGRect(x:0,y:0,width:1400,height:1000),configuration:cfg); win.contentView=w; win.orderBack(nil)
let steps:[(String,Double)]=[
("localStorage.removeItem('xpTxOpen');location.hash='explore';0",1.5),
("(function(){var t=document.getElementById('xpTxT');return JSON.stringify({btn:t&&t.textContent,exp:t&&t.getAttribute('aria-expanded'),mini:document.querySelectorAll('.tx-m').length,rows:document.querySelectorAll('.lane.tx-row').length})})()",0.1),
("document.getElementById('xpTxT').click();1",0.6),
("(function(){var t=document.getElementById('xpTxT');return JSON.stringify({btn:t.textContent,exp:t.getAttribute('aria-expanded'),bars:document.querySelectorAll('.tx-b').length,rows:document.querySelectorAll('.lane.tx-row').length,groups:[].map.call(document.querySelectorAll('.tx-gl'),function(x){return x.textContent}).join(','),stored:localStorage.getItem('xpTxOpen')})})()",0.1),
("document.querySelector('#xpRange button').click();1",0.6),
("(function(){var t=document.getElementById('xpTxT');return JSON.stringify({afterRange:t.getAttribute('aria-expanded'),bars:document.querySelectorAll('.tx-b').length})})()",0.1),
("document.getElementById('xpTx').click();1",0.5),
("JSON.stringify({hidden:!document.getElementById('xpTxT')})",0.1),
("document.getElementById('xpTx').click();document.getElementById('xpTxT').click();1",0.5),
("JSON.stringify({collapsedAgain:document.getElementById('xpTxT').getAttribute('aria-expanded'),errs:window.__errs})",0.1)
]
var i=0
func run(){ if i>=steps.count {exit(0)}; let (js,wait)=steps[i]; i+=1
 w.evaluateJavaScript(js){r,e in if let s=r as? String { print(s.prefix(900)) }; if let e=e {print("ERR step",i,e)}; DispatchQueue.main.asyncAfter(deadline:.now()+wait){run()}}}
class D:NSObject,WKNavigationDelegate{func webView(_ v:WKWebView,didFinish n:WKNavigation!){DispatchQueue.main.asyncAfter(deadline:.now()+1.5){run()}}}
let d=D();w.navigationDelegate=d;let u=URL(fileURLWithPath:a[1]);w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline:.now()+60){print("timeout");exit(2)}
app.run()
