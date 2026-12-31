import Foundation
import Vision
import ImageIO

// One local PNG per call. No file access, model downloads or network requests.
func runOCR() throws {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans","en-US"]
    request.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(data: data, options: [:])
    try handler.perform([request])
    let blocks: [[String:Any]] = (request.results ?? []).compactMap { item in
        guard let text = item.topCandidates(1).first else { return nil }
        let box = item.boundingBox
        return ["text": text.string, "x": box.minX, "y": 1.0 - box.midY, "height": box.height]
    }
    let output = try JSONSerialization.data(withJSONObject: blocks, options: [])
    FileHandle.standardOutput.write(output)
}
do { try runOCR() } catch { exit(1) }
