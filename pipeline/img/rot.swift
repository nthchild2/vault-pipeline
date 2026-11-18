import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
struct Slice: Decodable { let path:String; let off:Int; let ts:String; let plen:Int? }
struct Series: Decodable { let id:String; let rows:Int; let cols:Int; let signed:Bool; let ri:Double; let rs:Double; let wc:Double?; let ww:Double?; let auto:Bool; let maxDim:Int; let slices:[Slice]; let out:String }
func ljpeg(_ d:[UInt8], rows:Int, cols:Int) -> [UInt16]? {
  var i=0; let n=d.count
  var tabs:[Int:( mincode:[Int], maxcode:[Int], valptr:[Int], vals:[UInt8])]=[:]
  var pred=1, pt=0, table=0, ri=0, prec=16
  guard n>2, d[0]==0xFF, d[1]==0xD8 else {return nil}
  i=2
  var start = -1
  while i<n-1 {
    guard d[i]==0xFF else { i+=1; continue }
    let m=d[i+1]; i+=2
    if m==0xD9 {break}
    let len=Int(d[i])<<8|Int(d[i+1])
    if m==0xC4 {
      var p=i+2; let e=i+len
      while p<e {
        let tc=Int(d[p]&0x0F); p+=1
        var cnt=[Int](repeating:0,count:17); var tot=0
        for k in 1...16 {cnt[k]=Int(d[p]); p+=1; tot+=cnt[k]}
        let vals=Array(d[p..<p+tot]); p+=tot
        var mn=[Int](repeating:0,count:18), mx=[Int](repeating:-1,count:18), vp=[Int](repeating:0,count:18)
        var code=0, idx=0
        for k in 1...16 { if cnt[k]>0 { vp[k]=idx; mn[k]=code; code+=cnt[k]; idx+=cnt[k]; mx[k]=code-1 } ; code<<=1 }
        tabs[tc]=(mn,mx,vp,vals)
      }
    } else if m==0xC3 { prec=Int(d[i+2]) }
    else if m==0xDD { ri=Int(d[i+2])<<8|Int(d[i+3]) }
    else if m==0xDA {
      table=Int(d[i+4]>>4 & 0x0F)
      pred=Int(d[i+5]); pt=Int(d[i+7]&0x0F)
      start=i+len; break
    }
    i+=len
  }
  guard start>0, let t=tabs[table] else {return nil}
  var out=[UInt16](repeating:0,count:rows*cols)
  var p=start; var bitbuf:UInt32=0; var bits=0
  let zero=1<<(prec-pt-1)
  var cnt=0
  d.withUnsafeBufferPointer { dp in
  out.withUnsafeMutableBufferPointer { o in
  t.mincode.withUnsafeBufferPointer { mn in t.maxcode.withUnsafeBufferPointer { mx in t.valptr.withUnsafeBufferPointer { vp in t.vals.withUnsafeBufferPointer { vals in
    @inline(__always) func fill(){ while bits<=16 && p<n {
      var b=dp[p]
      if b==0xFF { let nx = p+1<n ? dp[p+1]:0xD9
        if nx==0 { p+=2 } else if nx>=0xD0 && nx<=0xD7 { break } else { b=0; bitbuf=bitbuf<<8; bits+=8; if p>=n {break}; continue } } else {p+=1}
      bitbuf=(bitbuf<<8)|UInt32(b); bits+=8 } 
      if bits<=16 { bitbuf=bitbuf<<8; bits+=8 }
    }
    var x=0
    for idx in 0..<(rows*cols) {
      if ri>0 && cnt==ri { bits=0; bitbuf=0; while p+1<n && !(dp[p]==0xFF && dp[p+1]>=0xD0 && dp[p+1]<=0xD7){p+=1}; p+=2; cnt=0; x=0 }
      fill()
      var code=0; var l=0; var s=0
      repeat { l+=1; code=(code<<1)|Int((bitbuf>>UInt32(bits-1))&1); bits-=1 } while l<=16 && (mx[l] < code || mx[l] < 0)
      if l<=16 { s=Int(vals[vp[l]+code-mn[l]]) }
      var dv=0
      if s==16 { dv=32768 }
      else if s>0 { fill(); let v=Int((bitbuf>>UInt32(bits-s))&((1<<UInt32(s))-1)); bits-=s; dv = v < (1<<(s-1)) ? v-(1<<s)+1 : v }
      var pr:Int
      let col=idx%cols
      if idx==0 || cnt==0 && ri>0 { pr=zero }
      else if idx<cols { pr=Int(o[idx-1]) }
      else if col==0 { pr=Int(o[idx-cols]) }
      else {
        let a=Int(o[idx-1]), b=Int(o[idx-cols]), c=Int(o[idx-cols-1])
        switch pred { case 1:pr=a; case 2:pr=b; case 3:pr=c; case 4:pr=a+b-c; case 5:pr=a+(b-c)>>1; case 6:pr=b+(a-c)>>1; case 7:pr=(a+b)>>1; default:pr=a }
      }
      o[idx]=UInt16(truncatingIfNeeded:pr+dv); cnt+=1; x+=1
    }
  }}}}}}
  return out
}
func frame(_ s:Slice, _ se:Series) -> [Double]? {
  guard let data=FileManager.default.contents(atPath:s.path) else {return nil}
  let bytes=[UInt8](data)
  var raw:[UInt16]
  if s.ts=="1.2.840.10008.1.2.4.70" || s.ts=="1.2.840.10008.1.2.4.57" {
    var p=s.off; var comp=[UInt8](); var first=true
    while p+8<=bytes.count {
      let g=UInt16(bytes[p])|UInt16(bytes[p+1])<<8, e=UInt16(bytes[p+2])|UInt16(bytes[p+3])<<8
      let l=Int(bytes[p+4])|Int(bytes[p+5])<<8|Int(bytes[p+6])<<16|Int(bytes[p+7])<<24
      p+=8
      if g==0xFFFE && e==0xE0DD {break}
      if !first { comp.append(contentsOf:bytes[p..<min(p+l,bytes.count)]) }
      first=false; p+=l
    }
    guard let r=ljpeg(comp,rows:se.rows,cols:se.cols) else {return nil}
    raw=r
  } else {
    raw=[UInt16](repeating:0,count:se.rows*se.cols)
    for i in 0..<raw.count { let q=s.off+2*i; if q+1<bytes.count { raw[i]=UInt16(bytes[q])|UInt16(bytes[q+1])<<8 } }
  }
  return raw.map { v in let x:Double = se.signed ? Double(Int16(bitPattern:v)) : Double(v); return x*se.rs+se.ri }
}
func jpeg(_ px:[Double], _ w:Int,_ h:Int,_ lo:Double,_ hi:Double,_ maxDim:Int,_ path:String){
  var b=[UInt8](repeating:0,count:w*h)
  let k=255.0/max(hi-lo,1e-6)
  for i in 0..<px.count { b[i]=UInt8(max(0,min(255,(px[i]-lo)*k))) }
  let cs=CGColorSpaceCreateDeviceGray()
  let img=b.withUnsafeMutableBytes { rp -> CGImage? in
    let c=CGContext(data:rp.baseAddress,width:w,height:h,bitsPerComponent:8,bytesPerRow:w,space:cs,bitmapInfo:0); return c?.makeImage() }
  guard var im=img else {return}
  let m=max(w,h)
  if m>maxDim { let f=Double(maxDim)/Double(m); let nw=Int(Double(w)*f), nh=Int(Double(h)*f)
    let c=CGContext(data:nil,width:nw,height:nh,bitsPerComponent:8,bytesPerRow:nw,space:cs,bitmapInfo:0)!
    c.interpolationQuality = .high; c.draw(im,in:CGRect(x:0,y:0,width:nw,height:nh)); im=c.makeImage()! }
  let dst=CGImageDestinationCreateWithURL(URL(fileURLWithPath:path) as CFURL,UTType.jpeg.identifier as CFString,1,nil)!
  CGImageDestinationAddImage(dst,im,[kCGImageDestinationLossyCompressionQuality:0.8] as CFDictionary)
  CGImageDestinationFinalize(dst)
}
struct RotPlan: Decodable { let series:Series; let px:Double; let dz:Double; let mode:String; let lo:Double; let hi:Double; let frames:Int; let ds:Int; let out:String }
let rp=try JSONDecoder().decode(RotPlan.self,from:Data(contentsOf:URL(fileURLWithPath:CommandLine.arguments[1])))
let se=rp.series
let N0=se.cols, ds=rp.ds, N=N0/ds, Zs=se.slices.count
print("loading",Zs,N)
var vol=[Float](repeating:0,count:N*N*Zs)
let dq=DispatchQueue(label:"x")
DispatchQueue.concurrentPerform(iterations:Zs){ z in
  guard let f=frame(se.slices[z],se) else {return}
  var tmp=[Float](repeating:0,count:N*N)
  for y in 0..<N { for x in 0..<N { var s=0.0; for a in 0..<ds { for b in 0..<ds { s+=f[(y*ds+a)*N0+x*ds+b] } }; tmp[y*N+x]=Float(s/Double(ds*ds)) } }
  dq.sync { for i in 0..<N*N { vol[z*N*N+i]=tmp[i] } }
}
let vstep=rp.dz/(rp.px*Double(ds))
let H=Int(Double(Zs)*vstep)
try? FileManager.default.createDirectory(atPath:rp.out,withIntermediateDirectories:true)
let c=Double(N)/2
let yLimit=Int(Double(N)*(CommandLine.arguments.count>2 ? Double(CommandLine.arguments[2])! : 1.0))
DispatchQueue.concurrentPerform(iterations:rp.frames){ fi in
  let th=Double(fi)/Double(rp.frames)*2*Double.pi, ct=cos(th), st=sin(th)
  var acc=[Double](repeating:0,count:N*H)
  for row in 0..<H {
    let zf=Double(row)/vstep; let z=min(Zs-1,Int(zf))
    for u in 0..<N {
      let uu=Double(u)-c; var best:Float = -1e9; var sum:Float=0; var n=0
      for v in stride(from:-Int(c),to:Int(c),by:1) {
        let vv=Double(v); let x=Int(c+uu*ct-vv*st), y=Int(c+uu*st+vv*ct)
        if x<0||y<0||x>=N||y>=N||y>yLimit {continue}
        let val=vol[z*N*N+y*N+x]
        if val>best {best=val}; sum+=val; n+=1
      }
      acc[(H-1-row)*N+u]=rp.mode=="max" ? Double(best) : (n>0 ? Double(sum)/Double(N) : 0)
    }
  }
  jpeg(acc,N,H,rp.lo,rp.hi,700,rp.out+String(format:"/%04d.jpg",fi))
}
print("done")
