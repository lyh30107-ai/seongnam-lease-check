// macOS on-device OCR. Images and tokens stay in the caller's private temporary directory.
import AppKit
import Foundation
import PDFKit
import Vision

struct Token: Encodable { let text: String; let confidence: Float; let bbox_norm: [Double] }
struct Page: Encodable { let page: Int; let tokens: [Token] }
struct Document: Encodable { let pages: [Page] }

func recognize(_ directory: URL) throws {
    guard let pdf = PDFDocument(url: directory.appendingPathComponent("source.pdf")),
          !pdf.isLocked, (1...10).contains(pdf.pageCount) else { throw CocoaError(.fileReadCorruptFile) }
    var pages = [Page]()
    for index in 0..<pdf.pageCount {
        let result: Page = try autoreleasepool {
            guard let page = pdf.page(at: index) else { throw CocoaError(.fileReadCorruptFile) }
            let size = page.bounds(for: .cropBox).size
            guard size.width > 0, size.height > 0 else { throw CocoaError(.fileReadCorruptFile) }
            let scale = 1600 / max(size.width, size.height)
            let image = page.thumbnail(of: NSSize(width: size.width * scale, height: size.height * scale), for: .cropBox)
            var rect = NSRect(origin: .zero, size: image.size)
            guard let cg = image.cgImage(forProposedRect: &rect, context: nil, hints: nil),
                  let png = NSBitmapImageRep(cgImage: cg).representation(using: .png, properties: [:])
            else { throw CocoaError(.fileReadCorruptFile) }
            try png.write(to: directory.appendingPathComponent("page-\(index + 1).png"))
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["ko-KR","en-US"]
            request.usesLanguageCorrection = false
            try VNImageRequestHandler(cgImage: cg).perform([request])
            let tokens = (request.results ?? []).compactMap { item -> Token? in
                guard let hit = item.topCandidates(1).first, !hit.string.isEmpty else { return nil }
                let b = item.boundingBox
                return Token(text:hit.string, confidence:hit.confidence,
                             bbox_norm:[max(0,b.minX),max(0,1-b.maxY),min(1,b.maxX),min(1,1-b.minY)])
            }
            return Page(page:index + 1, tokens:tokens)
        }
        pages.append(result)
    }
    try JSONEncoder().encode(Document(pages:pages)).write(to: directory.appendingPathComponent("ocr.json"))
}
do { try recognize(URL(fileURLWithPath: CommandLine.arguments[1])) }
catch { exit(1) }
