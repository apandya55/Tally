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

// Handwriting is often split into several segments. Read them in order: rows top
// to bottom, then left to right.
func ordered(_ results: [VNRecognizedTextObservation]) -> [VNRecognizedTextObservation] {
    results.sorted { left, right in
        let leftRow = ((1 - left.boundingBox.midY) * 2).rounded(), rightRow = ((1 - right.boundingBox.midY) * 2).rounded()
        return leftRow == rightRow ? left.boundingBox.minX < right.boundingBox.minX : leftRow < rightRow
    }
}

// The best joined readings: every segment's top choice first, then one segment
// at a time swapped for one of its alternatives.
func joined(_ results: [VNRecognizedTextObservation], top: Int) -> [String] {
    let options = ordered(results).map { $0.topCandidates(top).map { $0.string } }.filter { !$0.isEmpty }
    let best = options.map { $0[0] }
    var out = [best.joined(separator: " ")]
    for (index, choices) in options.enumerated() {
        for choice in choices.dropFirst() {
            var row = best
            row[index] = choice
            out.append(row.joined(separator: " "))
        }
    }
    return out
}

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
        // One handler for both passes, so the picture is prepared once.
        let handler = VNImageRequestHandler(cgImage: image)
        try handler.perform([ocr])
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
        let text = joined(ocr.results ?? [], top: 1).first ?? ""
        let confidence = ordered(ocr.results ?? []).compactMap { $0.topCandidates(1).first.map { Double($0.confidence) } }.min() ?? 0.0
        var answer: [String: Any] = ["text": text, "confidence": confidence]
        // Other readings, so Tally's own recognizer can choose among them. A second
        // pass flips language correction, which helps names and hurts sentences.
        if request["candidates"] as? Bool == true {
            var found = joined(ocr.results ?? [], top: 4)
            let other = VNRecognizeTextRequest()
            other.recognitionLevel = .accurate
            other.usesLanguageCorrection = !ocr.usesLanguageCorrection
            other.recognitionLanguages = ["en-US"]
            if (try? handler.perform([other])) != nil {
                found += joined(other.results ?? [], top: 4)
            }
            var seen = Set<String>()
            answer["candidates"] = found.filter { !$0.isEmpty && seen.insert($0).inserted }
        }
        emit(answer)
    } catch {
        emit([:])
    }
}
