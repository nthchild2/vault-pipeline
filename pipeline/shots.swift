import Cocoa
import WebKit
// usage: shots file width outdir dark(0/1) tabs...
let a=CommandLine.arguments
let W=CGFloat(Double(a[2])!), out=a[3], dark=a[4]=="1"; let tabs=Array(a[5...])
let app=NSApplication.shared; app.setActivationPolicy(.prohibited)
let cfg=WKWebViewConfiguration()
let us=WKUserScript(source:"window.__errs=[];window.addEventListener('error',function(e){window.__errs.push(String(e.message)+' @'+(e.filename||'').split('/').pop()+':'+e.lineno)});var _ce=console.error;console.error=function(){window.__errs.push([].map.call(arguments,function(x){return x&&x.stack||String(x)}).join(' '));_ce.apply(console,arguments)};",injectionTime:.atDocumentStart,forMainFrameOnly:true)
cfg.userContentController.addUserScript(us)
let win=NSWindow(contentRect:CGRect(x:0,y:0,width:W,height:900),styleMask:[.borderless],backing:.buffered,defer:false)
let w=WKWebView(frame:CGRect(x:0,y:0,width:W,height:900),configuration:cfg)
win.contentView=w; if dark { win.appearance=NSAppearance(named:.darkAqua); w.appearance=NSAppearance(named:.darkAqua) } else { w.appearance=NSAppearance(named:.aqua) }
win.orderBack(nil)
var i=0
func next(){ if i>=tabs.count {exit(0)}; let t=tabs[i]; i+=1
  w.evaluateJavaScript("location.hash='\(t)';0"){_,_ in
    DispatchQueue.main.asyncAfter(deadline:.now()+1.6){
      let js="JSON.stringify({h:document.documentElement.scrollHeight,sw:document.documentElement.scrollWidth,cw:document.documentElement.clientWidth,errs:window.__errs.splice(0),fail:(document.querySelector('#main .loading')||{}).textContent||'',broken:[].filter.call(document.images,function(x){return x.complete&&x.naturalWidth===0}).length})"
      w.evaluateJavaScript(js){r,_ in
        let s=(r as? String) ?? "{}"; print(t,s.prefix(1400))
        let d=(try? JSONSerialization.jsonObject(with:s.data(using:.utf8)!)) as? [String:Any]
        let h=CGFloat((d?["h"] as? Int) ?? 900)
        let H=min(h,9000)
        w.setFrameSize(CGSize(width:W,height:H)); win.setContentSize(CGSize(width:W,height:H))
        DispatchQueue.main.asyncAfter(deadline:.now()+0.9){
          let c=WKSnapshotConfiguration(); c.rect=CGRect(x:0,y:0,width:W,height:H); c.afterScreenUpdates=true
          w.takeSnapshot(with:c){img,err in
            if let img=img, let tf=img.tiffRepresentation, let rep=NSBitmapImageRep(data:tf), let j=rep.representation(using:.jpeg,properties:[.compressionFactor:0.72]) {
              try? j.write(to:URL(fileURLWithPath:out+"/"+t.replacingOccurrences(of:"?",with:"_")+(dark ? "_d":"")+"_\(Int(W)).jpg")) } else {print("snap fail",err ?? "")}
            w.setFrameSize(CGSize(width:W,height:900)); next() }
        }
      }
    }
  }
}
class D:NSObject,WKNavigationDelegate{ func webView(_ v:WKWebView,didFinish n:WKNavigation!){ DispatchQueue.main.asyncAfter(deadline:.now()+1.5){next()} } }
let d=D(); w.navigationDelegate=d
let u=URL(fileURLWithPath:a[1]); w.loadFileURL(u,allowingReadAccessTo:u.deletingLastPathComponent())
DispatchQueue.main.asyncAfter(deadline:.now()+180){print("timeout");exit(2)}
app.run()
