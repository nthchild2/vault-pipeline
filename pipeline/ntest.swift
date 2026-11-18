import Cocoa
import WebKit
let a=CommandLine.arguments
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let cfg=WKWebViewConfiguration()
cfg.userContentController.addUserScript(WKUserScript(source:"window.__errs=[];window.addEventListener('error',function(e){window.__errs.push(String(e.message)+' @'+e.lineno)});",injectionTime:.atDocumentStart,forMainFrameOnly:true))
let win=NSWindow(contentRect:CGRect(x:0,y:0,width:1400,height:1000),styleMask:[.borderless],backing:.buffered,defer:false)
let w=WKWebView(frame:CGRect(x:0,y:0,width:1400,height:1000),configuration:cfg); win.contentView=w; win.orderBack(nil)
let steps:[(String,Double)]=[
("location.hash='sleep';0",1.6),
("(function(){return JSON.stringify({sum:document.getElementById('nSum').textContent.slice(0,400),lanes:[].map.call(document.querySelectorAll('#nCh h4'),function(h){return h.textContent}).join(' | ')})})()",0.1),
("(function(){var w=D.watchNights.filter(function(x){return !window.__CPAP[x]&&x>'2025-06'})[3];var e=document.getElementById('nDate');e.value=w;e.onchange({target:e});return w})()",1.2),
("(function(){return JSON.stringify({sum:document.getElementById('nSum').textContent.slice(0,300),lanes:[].map.call(document.querySelectorAll('#nCh h4'),function(h){return h.textContent}).join(' | '),ev:document.getElementById('nEv').innerHTML.length})})()",0.1),
("(function(){var e=document.getElementById('nDate');e.value='2026-10-28';e.onchange({target:e});return 1})()",1.2),
("(function(){return JSON.stringify({sum:document.getElementById('nSum').textContent.slice(0,300),lanes:[].map.call(document.querySelectorAll('#nCh h4'),function(h){return h.textContent}).join(' | ')})})()",0.1),
("document.getElementById('nNext').click();1",1.2),
("(function(){return JSON.stringify({date:document.getElementById('nDate').value,sum:document.getElementById('nSum').textContent.slice(0,160)})})()",0.1),
("document.getElementById('nPrev').click();document.getElementById('nPrev').click();1",1.4),
("(function(){return JSON.stringify({date:document.getElementById('nDate').value,sum:document.getElementById('nSum').textContent.slice(0,160)})})()",0.1),
("(function(){var e=document.getElementById('nDate');e.value='2023-01-05';e.onchange({target:e});return 1})()",1.0),
("(function(){return JSON.stringify({sum:document.getElementById('nSum').textContent.slice(0,160),errs:window.__errs})})()",0.1)
]
var i=0
func run(){ if i>=steps.count {exit(0)}; let (js,wait)=steps[i]; i+=1
 w.evaluateJavaScript(js){r,e in if let s=r as? String { print(s.prefix(900)) }; if let e=e {print("ERR step",i,e)}; DispatchQueue.main.asyncAfter(deadline:.now()+wait){run()}}}
class D:NSObject,WKNavigationDelegate{func webView(_ v:WKWebView,didFinish n:WKNavigation!){DispatchQueue.main.asyncAfter(deadline:.now()+1.5){run()}}}
let d=D();w.navigationDelegate=d;let u=URL(fileURLWithPath:a[1]);w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline:.now()+60){print("timeout");exit(2)}
app.run()
