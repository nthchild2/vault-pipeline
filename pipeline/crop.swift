import Cocoa
let a=CommandLine.arguments; let img=NSImage(contentsOfFile:a[1])!; var r=CGRect(x:0,y:0,width:0,height:0)
let cg=img.cgImage(forProposedRect:&r,context:nil,hints:nil)!; let h=Int(a[3])!; let y0=a.count>4 ? Int(a[4])! : 0
let c=cg.cropping(to:CGRect(x:0,y:y0,width:cg.width,height:h))!; let rep=NSBitmapImageRep(cgImage:c)
try! rep.representation(using:.jpeg,properties:[:])!.write(to:URL(fileURLWithPath:a[2]))
