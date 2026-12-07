// Draws the app icon: swift scripts/make_icon.swift out.png [ios]   (scripts/icons.sh writes all sizes)
// "ios": a square without transparent corners (iOS rounds home-screen icons itself)
import Cocoa

let ios = CommandLine.arguments.count > 2 && CommandLine.arguments[2] == "ios"
let size: CGFloat = 1024
let img = NSImage(size: NSSize(width: size, height: size))
img.lockFocus()
let inset: CGFloat = 100
let r = NSRect(x: inset, y: inset, width: size - 2 * inset, height: size - 2 * inset)
let bg = ios ? NSBezierPath(rect: NSRect(x: 0, y: 0, width: size, height: size))
             : NSBezierPath(roundedRect: r, xRadius: 185, yRadius: 185)
NSGradient(starting: NSColor(calibratedRed: 0.99, green: 0.98, blue: 0.95, alpha: 1),
           ending: NSColor(calibratedRed: 0.91, green: 0.89, blue: 0.84, alpha: 1))!.draw(in: bg, angle: -90)
if !ios {
    NSColor(calibratedWhite: 0, alpha: 0.12).setStroke()
    bg.lineWidth = 6
    bg.stroke()
}
// "TeX" set in a serif, with a green insertion bar and a red strike
let para = NSMutableParagraphStyle()
para.alignment = .center
let font = NSFont(name: "Times New Roman Bold", size: 330) ?? NSFont.boldSystemFont(ofSize: 300)
let s = NSAttributedString(string: "TeX", attributes: [.font: font, .foregroundColor: NSColor(calibratedWhite: 0.13, alpha: 1), .paragraphStyle: para])
s.draw(in: NSRect(x: inset, y: 420, width: size - 2 * inset, height: 380))
NSColor(calibratedRed: 0.64, green: 0.23, blue: 0.16, alpha: 1).setFill()
NSBezierPath(roundedRect: NSRect(x: 230, y: 330, width: 330, height: 34), xRadius: 17, yRadius: 17).fill()
NSColor(calibratedRed: 0.12, green: 0.48, blue: 0.24, alpha: 1).setFill()
NSBezierPath(roundedRect: NSRect(x: 230, y: 250, width: 564, height: 34), xRadius: 17, yRadius: 17).fill()
NSColor(calibratedRed: 0.85, green: 0.64, blue: 0.11, alpha: 1).setFill()
NSBezierPath(ovalIn: NSRect(x: 640, y: 300, width: 120, height: 120)).fill()
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
