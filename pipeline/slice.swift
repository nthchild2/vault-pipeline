import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
let a=CommandLine.arguments; let hh=Int(a[2])!
let src=CGImageSourceCreateWithURL(URL(fileURLWithPath:a[1]) as CFURL,nil)!; let im=CGImageSourceCreateImageAtIndex(src,0,nil)!
var y=0,i=0; let scale=im.width/Int(a[3])!
let H=hh*scale
while y<im.height { let c=im.cropping(to:CGRect(x:0,y:y,width:im.width,height:min(H,im.height-y)))!
 let out=a[1].replacingOccurrences(of:".jpg",with:"")+".p\(i).jpg"
 let d=CGImageDestinationCreateWithURL(URL(fileURLWithPath:out) as CFURL,UTType.jpeg.identifier as CFString,1,nil)!
 CGImageDestinationAddImage(d,c,[kCGImageDestinationLossyCompressionQuality:0.72] as CFDictionary);CGImageDestinationFinalize(d);print(out.split(separator:"/").last!);y+=H;i+=1}
