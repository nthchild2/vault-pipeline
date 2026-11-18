import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
struct Sl: Decodable { let path:String; let off:Int }
let a=CommandLine.arguments
let sl=try JSONDecoder().decode([Sl].self,from:Data(contentsOf:URL(fileURLWithPath:a[1])))
let N=584, Z=sl.count, out=a[2]
var vol=[UInt16](repeating:0,count:N*N*Z)
for (z,s) in sl.enumerated(){ let d=[UInt8](FileManager.default.contents(atPath:s.path)!)
  for i in 0..<N*N { vol[z*N*N+i]=UInt16(d[s.off+2*i])|UInt16(d[s.off+2*i+1])<<8 } }
let P:[(Double,Double)]=[(100,352),(128,292),(170,236),(205,184),(238,128),(268,99),(295,88),(325,92),(354,112),(384,160),(408,222),(446,288),(474,352)]
func cr(_ p0:Double,_ p1:Double,_ p2:Double,_ p3:Double,_ t:Double)->Double{0.5*((2*p1)+(-p0+p2)*t+(2*p0-5*p1+4*p2-p3)*t*t+(-p0+3*p1-3*p2+p3)*t*t*t)}
var path=[(Double,Double)]()
for i in 0..<P.count-1 { let p0=P[max(0,i-1)],p1=P[i],p2=P[i+1],p3=P[min(P.count-1,i+2)]
  for k in 0..<60 { let t=Double(k)/60; path.append((cr(p0.0,p1.0,p2.0,p3.0,t),cr(p0.1,p1.1,p2.1,p3.1,t))) } }
// resample to equal arc length
var arc=[0.0]; for i in 1..<path.count { arc.append(arc[i-1]+hypot(path[i].0-path[i-1].0,path[i].1-path[i-1].1)) }
let W=Int(arc.last!)
var eq=[(Double,Double,Double,Double)](); var j=0
for w in 0..<W { let s=Double(w); while j<arc.count-2 && arc[j+1]<s {j+=1}
  let dx=path[j+1].0-path[j].0, dy=path[j+1].1-path[j].1, l=max(hypot(dx,dy),1e-6); eq.append((path[j].0,path[j].1,-dy/l,dx/l)) }
let z0=20,z1=min(Z,330), H=z1-z0
var px=[Double](repeating:0,count:W*H)
for w in 0..<W { let (x,y,nx,ny)=eq[w]
  for z in z0..<z1 { var s=0.0,wt=0.0
    for t in -30...30 { let g=exp(-Double(t*t)/(2*14*14)); let X=Int(x+nx*Double(t)),Y=Int(y+ny*Double(t)); if X<0||Y<0||X>=N||Y>=N {continue}; s+=g*Double(vol[z*N*N+Y*N+X]); wt+=g }
    px[(z1-1-z)*W+w]=s/wt } }
var so=px.sorted(); let lo=so[Int(Double(so.count)*0.02)], hi=so[Int(Double(so.count)*0.9985)]
var b=[UInt8](repeating:0,count:W*H); for i in 0..<W*H { let t=max(0,min(1,(px[i]-lo)/(hi-lo))); b[i]=UInt8(255*pow(t,1.15)) }
let cs=CGColorSpaceCreateDeviceGray()
let im=b.withUnsafeMutableBytes{ rp in CGContext(data:rp.baseAddress,width:W,height:H,bitsPerComponent:8,bytesPerRow:W,space:cs,bitmapInfo:0)!.makeImage()! }
let dst=CGImageDestinationCreateWithURL(URL(fileURLWithPath:out) as CFURL,UTType.jpeg.identifier as CFString,1,nil)!
CGImageDestinationAddImage(dst,im,[kCGImageDestinationLossyCompressionQuality:0.85] as CFDictionary); CGImageDestinationFinalize(dst)
print(W,H)
