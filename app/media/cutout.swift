// cutout <photo> <out.png>: makes everything but the product transparent. catalog.py checks the result.
// Apple Vision, on this Mac, offline.
import CoreImage
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count == 3, let photo = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else { exit(2) }
let handler = VNImageRequestHandler(ciImage: photo)
let request = VNGenerateForegroundInstanceMaskRequest()
try handler.perform([request])
guard let found = request.results?.first else { exit(3) }  // no subject in the photo
let buffer = try found.generateMaskedImage(ofInstances: found.allInstances, from: handler, croppedToInstancesExtent: false)
try CIContext().writePNGRepresentation(
    of: CIImage(cvPixelBuffer: buffer), to: URL(fileURLWithPath: args[2]), format: .RGBA8,
    colorSpace: CGColorSpace(name: CGColorSpace.sRGB)!)
