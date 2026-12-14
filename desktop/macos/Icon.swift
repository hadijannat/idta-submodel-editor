// Application artwork follows the three layers in studio-assets/mark.svg.
import AppKit

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: destination, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
  for scale in [1, 2] {
    let n = size * scale
    let image = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8, samplesPerPixel: 4,
      hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    let context = NSGraphicsContext(bitmapImageRep: image)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    let factor = CGFloat(n) / 1024
    context.cgContext.scaleBy(x: factor, y: factor)
    let background = NSBezierPath(
      roundedRect: NSRect(x: 76, y: 76, width: 872, height: 872), xRadius: 194, yRadius: 194)
    let sh = NSShadow()
    sh.shadowBlurRadius = CGFloat(n) * 0.024
    sh.shadowOffset = CGSize(width: 0, height: -CGFloat(n) * 0.016)
    sh.shadowColor = NSColor.black.withAlphaComponent(0.18)
    NSGraphicsContext.saveGraphicsState()
    sh.set()
    NSColor.white.setFill()
    background.fill()
    NSGraphicsContext.restoreGraphicsState()
    NSGradient(starting: NSColor(srgbRed: 0.88, green: 0.95, blue: 0.96, alpha: 1), ending: .white)!
      .draw(in: background, angle: 80)
    NSColor.white.withAlphaComponent(0.68).setStroke()
    background.lineWidth = 7
    background.stroke()
    func layer(_ points: [(Int, Int)], _ r: CGFloat, _ g: CGFloat, _ b: CGFloat) {
      let path = NSBezierPath()
      for (index, point) in points.enumerated() {
        let p = NSPoint(x: point.0, y: 1024 - point.1)
        if index == 0 { path.move(to: p) } else { path.line(to: p) }
      }
      path.close()
      let color = NSColor(srgbRed: r / 255, green: g / 255, blue: b / 255, alpha: 1)
      color.setFill()
      color.setStroke()
      path.lineJoinStyle = .round
      path.lineWidth = 17
      path.fill()
      path.stroke()
    }
    layer([(512, 191), (810, 354), (512, 517), (214, 354)], 20, 52, 73)
    layer([(214, 444), (512, 608), (810, 444), (810, 549), (512, 710), (214, 549)], 0, 116, 111)
    layer([(214, 640), (512, 801), (810, 640), (810, 684), (512, 846), (214, 684)], 44, 176, 154)
    context.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()
    let suffix = scale == 1 ? "" : "@2x"
    try image.representation(using: .png, properties: [:])!.write(
      to: destination.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
  }
}
