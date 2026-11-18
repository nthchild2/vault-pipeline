import Cocoa
import WebKit
let a=CommandLine.arguments
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let cfg=WKWebViewConfiguration()
cfg.userContentController.addUserScript(WKUserScript(source:"window.__errs=[];window.addEventListener('error',function(e){window.__errs.push(String(e.message)+' @'+e.lineno)});",injectionTime:.atDocumentStart,forMainFrameOnly:true))
let win=NSWindow(contentRect:CGRect(x:0,y:0,width:1400,height:1000),styleMask:[.borderless],backing:.buffered,defer:false)
let w=WKWebView(frame:CGRect(x:0,y:0,width:1400,height:1000),configuration:cfg); win.contentView=w; win.orderBack(nil)
let steps:[(String,Double)]=[
 ("location.hash='explore?m=weight,lab:insulin,rhr&from=2023-01-01';0",1.0),
 ("(function(){var o={};o.lanes=document.querySelectorAll('.lane[data-id]').length;var p=document.querySelector('.lane[data-id] .lp');var r=p.getBoundingClientRect();p.dispatchEvent(new PointerEvent('pointermove',{clientX:r.left+r.width*.6,clientY:r.top+20,bubbles:true}));o.tip=document.getElementById('tip').textContent.slice(0,120);o.read=document.querySelector('.lane[data-id] .lv b').textContent;p.dispatchEvent(new PointerEvent('pointerdown',{clientX:r.left+r.width*.5,clientY:r.top+20,bubbles:true,pointerId:1,pointerType:'mouse'}));p.dispatchEvent(new PointerEvent('pointerup',{clientX:r.left+r.width*.7,clientY:r.top+20,bubbles:true,pointerId:1,pointerType:'mouse'}));o.a=new Date(XP.a).toISOString().slice(0,10);o.b=new Date(XP.b).toISOString().slice(0,10);document.querySelector('#xpMode [data-m=overlay]').click();o.overlayPaths=document.querySelectorAll('#xpStack .lane path').length;document.querySelector('#xpMode [data-m=lanes]').click();document.querySelector('#xpTr').click();o.lanes2=document.querySelectorAll('.lane[data-id]').length;var s=document.getElementById('xpPreset');s.value='4';s.onchange({target:s});o.preset=XP.sel.join(',');var q=document.getElementById('xpQ');q.value='ferr';q.oninput();return JSON.stringify(o)})()",0.6),
 ("location.hash='time';0",0.8),
 ("(function(){var o={};var R=document.getElementById('tlR');R.value=Math.round((Date.UTC(2024,0,5)-Date.UTC(2017,10,1))/864e5/7);R.oninput();o.date=document.getElementById('tlDate').textContent;o.flag=document.getElementById('tlFlag').textContent;o.alt=document.querySelector('[data-v=\"lab:alt\"]').textContent;o.story=document.getElementById('tlStory').textContent.slice(0,110);document.getElementById('tlPlay').click();return JSON.stringify(o)})()",1.2),
 ("(function(){var o={};o.after=document.getElementById('tlDate').textContent;document.getElementById('tlPlay').click();return JSON.stringify(o)})()",0.2),
 ("location.hash='sleep';0",1.2),
 ("(function(){var o={};o.sum=document.getElementById('nSum').textContent.slice(0,110);o.ev=document.querySelectorAll('#nEv [data-e]').length;document.querySelector('#nEv [data-e]').click();o.flow=document.querySelectorAll('#nFlow path').length;o.flowt=document.querySelector('#nFlow .dlabel').textContent;document.querySelector('.chip[data-n=\"2026-02-11\"]').click();return JSON.stringify(o)})()",0.8),
 ("(function(){var o={};o.sum=document.getElementById('nSum').textContent.slice(0,110);return JSON.stringify(o)})()",0.1),
 ("location.hash='heart';0",1.0),
 ("(function(){var o={};o.ecgT=document.getElementById('ecgT').textContent;var h=document.querySelector('#ecgS .hit'),r=h.getBoundingClientRect();h.dispatchEvent(new MouseEvent('click',{clientX:r.left+r.width*.3,clientY:r.top+40,bubbles:true}));o.ecgT2=document.getElementById('ecgT').textContent;o.routes=document.querySelectorAll('#rt svg').length;return JSON.stringify(o)})()",0.3),
 ("location.hash='imaging';0",1.0),
 ("(function(){var o={};o.study=document.getElementById('imTitle').textContent;document.querySelector('.stud[data-s=unknown]').click();o.study2=document.getElementById('imTitle').textContent;o.series=document.querySelectorAll('#imTh .thumb').length;o.rotHidden=document.getElementById('imRot').hidden;document.getElementById('imRot').click();o.n=document.getElementById('imN').textContent;document.getElementById('imPlay').click();document.getElementById('imCmp').click();o.two=document.querySelectorAll('.vp').length;return JSON.stringify(o)})()",1.0),
 ("(function(){var o={};o.n2=document.getElementById('imN').textContent;o.src=(document.getElementById('imA').src.split('/').slice(-3).join('/'));o.w=document.getElementById('imA').naturalWidth;document.getElementById('imPlay').click();return JSON.stringify(o)})()",0.2),
 ("location.hash='record';0",0.6),
 ("(function(){var o={};document.querySelector('[data-t=docs]').click();var q=document.getElementById('dq');q.value='insulina';q.oninput();o.n=document.getElementById('dn').textContent.slice(0,30);o.mark=document.querySelectorAll('#dl mark').length;REC.q='';return JSON.stringify(o)})()",0.2),
 ("location.hash='trends';0",0.6),
 ("(function(){var o={};document.querySelector('#trW [data-w=\"12\"]').click();o.rows=document.querySelectorAll('#trRank .rn').length;o.first=[].slice.call(document.querySelectorAll('#trRank .rn')).slice(0,6).map(function(e){return e.textContent}).join(', ');var s=document.getElementById('trLens');s.value='cai';s.onchange();o.lens=document.getElementById('trLensT').textContent.slice(-70);return JSON.stringify(o)})()",0.2),
 ("JSON.stringify(window.__errs)",0)]
var i=0
func run(){ if i>=steps.count {exit(0)}; let (js,wait)=steps[i]; i+=1
 w.evaluateJavaScript(js){r,e in if let s=r as? String { print(s.prefix(900)) }; if let e=e {print("ERR step",i,e)}; DispatchQueue.main.asyncAfter(deadline:.now()+wait){run()}}}
class D:NSObject,WKNavigationDelegate{func webView(_ v:WKWebView,didFinish n:WKNavigation!){DispatchQueue.main.asyncAfter(deadline:.now()+1.5){run()}}}
let d=D();w.navigationDelegate=d;let u=URL(fileURLWithPath:a[1]);w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline:.now()+60){print("timeout");exit(2)}
app.run()
