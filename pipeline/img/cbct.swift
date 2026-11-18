import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
struct Sl: Decodable { let path:String; let off:Int }
let a=CommandLine.arguments
let sl=try JSONDecoder().decode([Sl].self,from:Data(contentsOf:URL(fileURLWithPath:a[1])))
let N=Int(a[2])!, out=a[3]
let Z=sl.count
var vol=[UInt16](repeating:0,count:N*N*Z)
for (z,s) in sl.enumerated(){ let d=[UInt8](FileManager.default.contents(atPath:s.path)!)
  for i in 0..<N*N { vol[z*N*N+i]=UInt16(d[s.off+2*i])|UInt16(d[s.off+2*i+1])<<8 } }
var sample=[UInt16](); for i in stride(from:0,to:vol.count,by:101){sample.append(vol[i])}; sample.sort()
let lo=Double(sample[Int(Double(sample.count)*0.02)]), hi=Double(sample[Int(Double(sample.count)*0.9995)])
print("win",lo,hi)
func save(_ px:[UInt16],_ w:Int,_ h:Int,_ path:String,_ l:Double,_ u:Double){
  var b=[UInt8](repeating:0,count:w*h); for i in 0..<w*h { b[i]=UInt8(max(0,min(255,(Double(px[i])-l)*255/(u-l)))) }
  let cs=CGColorSpaceCreateDeviceGray()
  let im=b.withUnsafeMutableBytes{ rp in CGContext(data:rp.baseAddress,width:w,height:h,bitsPerComponent:8,bytesPerRow:w,space:cs,bitmapInfo:0)!.makeImage()! }
  let dst=CGImageDestinationCreateWithURL(URL(fileURLWithPath:path) as CFURL,UTType.jpeg.identifier as CFString,1,nil)!
  CGImageDestinationAddImage(dst,im,[kCGImageDestinationLossyCompressionQuality:0.8] as CFDictionary); CGImageDestinationFinalize(dst)
}
let fm=FileManager.default
for d in ["axial","coronal","sagittal","mip"] { try? fm.createDirectory(atPath:out+"/"+d,withIntermediateDirectories:true) }
var c=0
for z in stride(from:0,to:Z,by:6){ save(Array(vol[z*N*N..<(z+1)*N*N]),N,N,out+"/axial/"+String(format:"%04d.jpg",c),lo,hi); c+=1 }
print("axial",c); c=0
for y in stride(from:0,to:N,by:6){ var p=[UInt16](repeating:0,count:N*Z); for z in 0..<Z { for x in 0..<N { p[(Z-1-z)*N+x]=vol[z*N*N+y*N+x] } }; save(p,N,Z,out+"/coronal/"+String(format:"%04d.jpg",c),lo,hi); c+=1 }
print("coronal",c); c=0
for x in stride(from:0,to:N,by:6){ var p=[UInt16](repeating:0,count:N*Z); for z in 0..<Z { for y in 0..<N { p[(Z-1-z)*N+y]=vol[z*N*N+y*N+x] } }; save(p,N,Z,out+"/sagittal/"+String(format:"%04d.jpg",c),lo,hi); c+=1 }
print("sagittal",c)
// mean-intensity projections, like a plain film
var pa=[Double](repeating:0,count:N*Z), pl=[Double](repeating:0,count:N*Z)
for z in 0..<Z { for y in 0..<N { for x in 0..<N { let v=Double(vol[z*N*N+y*N+x]); pa[(Z-1-z)*N+x]+=v; pl[(Z-1-z)*N+y]+=v } } }
func norm(_ p:[Double])->[UInt16]{ let m=p.max()!; return p.map{UInt16($0/m*65535)} }
save(norm(pa),N,Z,out+"/mip/front.jpg",0,65535); save(norm(pl),N,Z,out+"/mip/side.jpg",0,65535)
