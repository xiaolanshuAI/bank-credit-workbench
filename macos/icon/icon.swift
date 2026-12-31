import AppKit
let output = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at:output,withIntermediateDirectories:true)
func rgb(_ hex:Int,_ alpha:CGFloat = 1)->NSColor {
    NSColor(srgbRed:CGFloat((hex>>16)&255)/255, green:CGFloat((hex>>8)&255)/255, blue:CGFloat(hex & 255)/255, alpha:alpha)
}
func shape()->NSBezierPath {
    let p=NSBezierPath()
    p.move(to:.init(x:416,y:100))
    p.line(to:.init(x:608,y:100))
    p.curve(to:.init(x:924,y:416),controlPoint1:.init(x:846,y:100),controlPoint2:.init(x:924,y:178))
    p.line(to:.init(x:924,y:608))
    p.curve(to:.init(x:608,y:924),controlPoint1:.init(x:924,y:846),controlPoint2:.init(x:846,y:924))
    p.line(to:.init(x:416,y:924))
    p.curve(to:.init(x:100,y:608),controlPoint1:.init(x:178,y:924),controlPoint2:.init(x:100,y:846))
    p.line(to:.init(x:100,y:416))
    p.curve(to:.init(x:416,y:100),controlPoint1:.init(x:100,y:178),controlPoint2:.init(x:178,y:100))
    p.close()
    return p
}
func draw(_ px:Int)throws -> Data{
    let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:px,pixelsHigh:px,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
    NSGraphicsContext.saveGraphicsState()
    defer{NSGraphicsContext.restoreGraphicsState()}
    NSGraphicsContext.current=NSGraphicsContext(bitmapImageRep:rep)!
    let c=NSGraphicsContext.current!.cgContext
    let s=CGFloat(px)/1024
    c.scaleBy(x:s,y:s)
    c.setShouldAntialias(true)
    let p=shape()
    c.saveGState()
    c.setShadow(offset:CGSize(width:0,height:-17*s),blur:22*s,color:rgb(0x0b3c36,0.28).cgColor)
    rgb(0x129984).setFill();p.fill()
    c.restoreGState()
    c.saveGState()
    p.addClip()
    NSGradient(colors:[rgb(0xa2f9dc),rgb(0x69e6c1),rgb(0x28bba4)])!.draw(in:p,angle:-58)
    let glow=NSGradient(colors:[rgb(0xffffff,0.44),rgb(0xffffff,0)])!
    glow.draw(fromCenter:.init(x:286,y:924),radius:0,toCenter:.init(x:286,y:924),radius:661,options:[])
    let reflection=NSBezierPath()
    reflection.move(to:.init(x:92,y:525))
    reflection.curve(to:.init(x:942,y:705),controlPoint1:.init(x:370,y:486),controlPoint2:.init(x:690,y:547))
    reflection.line(to:.init(x:950,y:950)); reflection.line(to:.init(x:92,y:950)); reflection.close()
    rgb(0xffffff,0.083).setFill();reflection.fill()
    if px>=64 {
        rgb(0x044039,0.2).setStroke();p.lineWidth=5;p.stroke()
        c.translateBy(x:0,y:-5);rgb(0xffffff,0.47).setStroke();p.lineWidth=9;p.stroke()
        c.translateBy(x:0,y:5)
    }
    c.restoreGState()
    let g = NSBezierPath()
    g.move(to:.init(x:276,y:609));g.line(to:.init(x:512,y:746));g.line(to:.init(x:748,y:609))
    for x in [354,512,670] {
        g.move(to:.init(x:x,y:523));g.line(to:.init(x:x,y:391))
    }
    g.move(to:.init(x:298,y:282));g.line(to:.init(x:726,y:282))
    g.lineWidth = px<=32 ? 76:70
    g.lineCapStyle = .round;g.lineJoinStyle = .round
    if px>=48 {
        c.saveGState();c.translateBy(x:0,y:-5);rgb(0xeafff8,0.61).setStroke();g.stroke();c.restoreGState()
        c.saveGState();c.translateBy(x:0,y:3);rgb(0x075843,0.24).setStroke();g.stroke();c.restoreGState()
    }
    rgb(0x102f37).setStroke();g.stroke()
    return rep.representation(using:.png,properties:[:])!
}
for n in [16,32,128,256,512] {
    for m in [1,2] {
        let url=output.appendingPathComponent("icon_\(n)x\(n)"+(m==2 ? "@2x":"")+".png")
        try draw(n*m).write(to:url)
    }
}
func pack(_ tag:String,_ data:Data)->Data {
  var n=UInt32(data.count+8).bigEndian
  var result=Data(tag.utf8)
  withUnsafeBytes(of:&n){ result.append(contentsOf:$0) }
  result.append(data)
  return result
}
let labels=["icp4","ic11","icp5","ic12","ic07","ic13","ic08","ic14","ic09","ic10"]
var payload=Data()
for (i,n) in [16,32,128,256,512].enumerated() {
    for m in [1,2] {
        let url=output.appendingPathComponent("icon_\(n)x\(n)"+(m==2 ? "@2x":"")+".png")
        payload.append(pack(labels[i*2+m-1],try Data(contentsOf:url)))
    }
}
let destination=URL(fileURLWithPath:CommandLine.arguments[2])
try pack("icns",payload).write(to:destination)
guard let image=NSImage(contentsOf:destination),image.isValid else{fatalError("Invalid icns")}
print("ICNS ready:",image.representations.count)
