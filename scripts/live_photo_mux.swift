// Live Photo metadata muxer for scripts/live_photo.py (build: swiftc -O scripts/live_photo_mux.swift -o .venv-video/bin/live-photo-mux).
//
//   live-photo-mux template <camera-live-photo.mov> <out.mov>   keep only the metadata tracks of a real iPhone Live Photo
//   live-photo-mux mux <video.mov> <template.mov> <out.mov>     video track (passthrough) + the template's metadata tracks,
//                                                               each linked to the video (cdsc), timing untouched
// The template carries live-photo-info per frame, the still-image transform and the still-image time (1.533 s), the
// set the Lock Screen accepts with the still in the middle of a 3 s, 30 fps clip.
import AVFoundation

func fail(_ msg: String) -> Never { FileHandle.standardError.write((msg + "\n").data(using: .utf8)!); exit(1) }

let args = CommandLine.arguments
guard args.count >= 4, ["template", "mux"].contains(args[1]), args[1] == "template" || args.count == 5 else {
    fail("usage: live-photo-mux template <live.mov> <out.mov> | mux <video.mov> <template.mov> <out.mov>")
}
let out = URL(fileURLWithPath: args.last!)
try? FileManager.default.removeItem(at: out)
let writer = try! AVAssetWriter(outputURL: out, fileType: .mov)
var pairs: [(AVAssetReaderTrackOutput, AVAssetWriterInput)] = []
var readers: [AVAssetReader] = []

func addTracks(_ asset: AVURLAsset, _ type: AVMediaType, linkTo video: AVAssetWriterInput?) -> AVAssetWriterInput? {
    let reader = try! AVAssetReader(asset: asset)
    var last: AVAssetWriterInput?
    for track in asset.tracks(withMediaType: type) {
        let output = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
        reader.add(output)
        let input = AVAssetWriterInput(mediaType: type, outputSettings: nil,
                                       sourceFormatHint: (track.formatDescriptions.first as! CMFormatDescription))
        input.expectsMediaDataInRealTime = false
        writer.add(input)
        if let video = video {
            input.addTrackAssociation(withTrackOf: video, type: AVAssetTrack.AssociationType.metadataReferent.rawValue)
        }
        pairs.append((output, input))
        last = input
    }
    readers.append(reader)
    return last
}

if args[1] == "template" {
    _ = addTracks(AVURLAsset(url: URL(fileURLWithPath: args[2])), .metadata, linkTo: nil)
} else {
    guard let video = addTracks(AVURLAsset(url: URL(fileURLWithPath: args[2])), .video, linkTo: nil) else { fail("no video track") }
    _ = addTracks(AVURLAsset(url: URL(fileURLWithPath: args[3])), .metadata, linkTo: video)
}
if pairs.count < 2 { fail("expected the Live Photo metadata tracks") }
readers.forEach { $0.startReading() }
writer.startWriting()
writer.startSession(atSourceTime: .zero)
let group = DispatchGroup()
for (i, (output, input)) in pairs.enumerated() {
    group.enter()
    input.requestMediaDataWhenReady(on: DispatchQueue(label: "track\(i)")) {
        while input.isReadyForMoreMediaData {
            guard let sample = output.copyNextSampleBuffer() else { input.markAsFinished(); group.leave(); return }
            if !input.append(sample) { fail("append failed: \(String(describing: writer.error))") }
        }
    }
}
group.wait()
let done = DispatchSemaphore(value: 0)
writer.finishWriting { done.signal() }
done.wait()
if writer.status != .completed { fail("write failed: \(String(describing: writer.error))") }
