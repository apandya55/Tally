import Foundation
import Vision
import ImageIO

// Reads one JSON request per line and answers with one JSON line. Everything
// runs through the Vision framework on this Mac.

func emit(_ value: [String: Any]) {
    let output = (try? JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed])) ?? Data("{}".utf8)
    print(String(data: output, encoding: .utf8) ?? "{}")
    fflush(stdout)
}

// Language correction helps words and damages codes and counts.
let wordTypes: Set<String> = [
    "name", "address", "city", "event_name", "frequency", "distance", "free_text", "yes_no",
]

while let line = readLine() {
    guard let bytes = line.data(using: .utf8),
          let request = try? JSONSerialization.jsonObject(with: bytes) as? [String: Any],
          let encoded = request["image"] as? String,
          let imageData = Data(base64Encoded: encoded),
          let source = CGImageSourceCreateWithData(imageData as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        emit([:])
        continue
    }
    let ocr = VNRecognizeTextRequest()
    ocr.recognitionLevel = .accurate
    ocr.usesLanguageCorrection = wordTypes.contains(request["field_type"] as? String ?? "")
    ocr.recognitionLanguages = ["en-US"]
    do {
        try VNImageRequestHandler(cgImage: image).perform([ocr])
        // A blank form needs each printed word and where it is.
        if request["words"] as? Bool == true {
            var words: [[Any]] = []
            for observation in ocr.results ?? [] {
                guard let best = observation.topCandidates(1).first else { continue }
                best.string.enumerateSubstrings(in: best.string.startIndex..., options: .byWords) { _, range, _, _ in
                    // Take in the symbols around a word ("#", ":") up to the next space.
                    var low = range.lowerBound, high = range.upperBound
                    while low > best.string.startIndex, best.string[best.string.index(before: low)] != " " { low = best.string.index(before: low) }
                    while high < best.string.endIndex, best.string[high] != " " { high = best.string.index(after: high) }
                    guard let box = try? best.boundingBox(for: low..<high)?.boundingBox else { return }
                    let word: [Any] = [box.minX, 1 - box.maxY, box.maxX, 1 - box.minY, String(best.string[low..<high])]
                    if let last = words.last, (last[0] as? Double) == box.minX, (last[4] as? String) == (word[4] as? String) { return }
                    words.append(word)
                }
            }
            emit(["words": words])
            continue
        }
        // Handwriting is often split into several segments. Join them in reading
        // order (rows top to bottom, then left to right) instead of keeping one.
        let segments = (ocr.results ?? []).compactMap { observation in
            observation.topCandidates(1).first.map { (observation.boundingBox, $0) }
        }.sorted { left, right in
            let leftRow = ((1 - left.0.midY) * 2).rounded(), rightRow = ((1 - right.0.midY) * 2).rounded()
            return leftRow == rightRow ? left.0.minX < right.0.minX : leftRow < rightRow
        }
        let text = segments.map { $0.1.string }.joined(separator: " ")
        let confidence = segments.map { Double($0.1.confidence) }.min() ?? 0.0
        emit(["text": text, "confidence": confidence])
    } catch {
        emit([:])
    }
}
