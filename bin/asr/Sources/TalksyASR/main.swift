//
//  main.swift
//  TalksyASR
//
//  Minimal CLI wrapper around SFSpeechRecognizer for offline batch testing.
//  Given an audio file and a locale, recognizes the audio and prints a
//  single line of JSON to stdout: {"success": true, "text": "..."} or
//  {"success": false, "error": "..."}.
//
//  Usage: TalksyASR <audio-file-path> <locale-identifier>
//  e.g.:  TalksyASR ./out.aiff fr-FR
//

import Foundation
import Speech

func emit(success: Bool, text: String? = nil, error: String? = nil) -> Never {
    var obj: [String: Any] = ["success": success]
    if let text { obj["text"] = text }
    if let error { obj["error"] = error }
    if let data = try? JSONSerialization.data(withJSONObject: obj),
       let json = String(data: data, encoding: .utf8) {
        print(json)
    } else {
        // Fallback if JSON serialization itself somehow fails.
        print("{\"success\": false, \"error\": \"internal JSON serialization failure\"}")
    }
    exit(success ? 0 : 1)
}

let arguments = CommandLine.arguments
guard arguments.count >= 3 else {
    FileHandle.standardError.write(
        "Usage: TalksyASR <audio-file-path> <locale-identifier>\n".data(using: .utf8)!
    )
    exit(2)
}

let audioPath = arguments[1]
let localeIdentifier = arguments[2]

func debugLog(_ s: String) {
    FileHandle.standardError.write((s + "\n").data(using: .utf8)!)
}

guard FileManager.default.fileExists(atPath: audioPath) else {
    emit(success: false, error: "audio file not found: \(audioPath)")
}
let audioURL = URL(fileURLWithPath: audioPath)

// --- 0. Sanity-check that the usage-description key is actually visible to
//        this process. If it's missing, requestAuthorization is liable to
//        either hang or fail silently rather than showing a prompt at all —
//        fail fast here instead, with a clear diagnostic, rather than hanging.
if Bundle.main.object(forInfoDictionaryKey: "NSSpeechRecognitionUsageDescription") == nil {
    debugLog("WARNING: NSSpeechRecognitionUsageDescription not found in this process's Info dictionary.")
    debugLog("This usually means the Info.plist wasn't embedded/found correctly.")
    debugLog("Bundle.main.bundlePath = \(Bundle.main.bundlePath)")
    emit(success: false, error: "NSSpeechRecognitionUsageDescription missing from process Info dictionary — " +
         "see TalksyASR/README.md, use the .app bundle packaging instead of the bare executable")
}

// --- 1. Authorization ---
// Blocks synchronously since this is a one-shot CLI tool, not an app with a run loop.
debugLog("Requesting speech recognition authorization (a system prompt may appear — check other Spaces/windows)...")
let authSemaphore = DispatchSemaphore(value: 0)
var authStatus: SFSpeechRecognizerAuthorizationStatus = .notDetermined

SFSpeechRecognizer.requestAuthorization { status in
    authStatus = status
    authSemaphore.signal()
}
let authWaitOutcome = authSemaphore.wait(timeout: .now() + 20)
if authWaitOutcome == .timedOut {
    debugLog("Authorization callback never fired within 20s.")
    emit(success: false, error: "authorization request timed out — no prompt appeared and TCC never responded. " +
         "Try the .app bundle packaging (see README) instead of the bare executable.")
}
debugLog("Authorization status: \(authStatus.rawValue)")

guard authStatus == .authorized else {
    let reason: String
    switch authStatus {
    case .denied: reason = "denied"
    case .restricted: reason = "restricted"
    case .notDetermined: reason = "notDetermined"
    default: reason = "unknown"
    }
    emit(success: false, error: "speech recognition not authorized (\(reason)) — grant access in " +
         "System Settings > Privacy & Security > Speech Recognition")
}

// --- 2. Recognizer setup ---
guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: localeIdentifier)) else {
    emit(success: false, error: "no recognizer available for locale '\(localeIdentifier)'")
}
guard recognizer.isAvailable else {
    emit(success: false, error: "recognizer for locale '\(localeIdentifier)' is not currently available")
}

let request = SFSpeechURLRecognitionRequest(url: audioURL)
request.shouldReportPartialResults = true
// Signals to the recognizer that this is longer, pause-including speech
// (as opposed to a short command/search utterance) — reduces how eagerly
// it segments a file into separate utterances at internal pauses.
request.taskHint = .dictation

// Prefer on-device recognition so results are stable/offline and don't depend on
// Apple's server-side model version at the time you happen to run this.
// Set TALKSY_ASR_FORCE_SERVER=1 to bypass this — useful for diagnosing whether
// a hang/timeout is caused by a missing/broken on-device language model
// (System Settings > Keyboard > Dictation) versus something else. Server mode
// needs an internet connection.
let forceServer = ProcessInfo.processInfo.environment["TALKSY_ASR_FORCE_SERVER"] == "1"
if recognizer.supportsOnDeviceRecognition && !forceServer {
    request.requiresOnDeviceRecognition = true
}

// --- 3. Run recognition ---
//
// Two known gaps with file-based (SFSpeechURLRecognitionRequest) recognition:
//   (a) `result.isFinal` can simply never arrive even though partial results
//       were delivered and recognition has clearly finished.
//   (b) the reverse — a long audio file with internal pauses (periods,
//       commas, ellipses) can get segmented into multiple utterances, each
//       producing its OWN `isFinal=true` callback, with the task continuing
//       to process further audio afterwards. Treating the first isFinal as
//       "the end" silently truncates everything after that pause.
//
// So isFinal is treated as "one segment is done", not "the whole task is
// done": committed segments accumulate, and the transcript is only handed
// back once updates (partial or final) have gone quiet for a short idle
// window — which correctly covers single-final, multi-final/segmented, and
// isFinal-never-fires cases with the same logic.
final class RecognitionCoordinator {
    private let lock = NSLock()
    private var committedSegments: [String] = []
    private var latestPartial: String = ""
    private var lastUpdate = Date()
    private var finished = false
    private(set) var resultError: String?

    var isFinished: Bool {
        lock.lock(); defer { lock.unlock() }
        return finished
    }

    func hasAnyText() -> Bool {
        lock.lock(); defer { lock.unlock() }
        return !committedSegments.isEmpty || !latestPartial.isEmpty
    }

    /// Combined best-guess transcript across every segment seen so far.
    func currentText() -> String {
        lock.lock(); defer { lock.unlock() }
        var parts = committedSegments
        if !latestPartial.isEmpty { parts.append(latestPartial) }
        return parts.joined(separator: " ")
    }

    func updatePartial(_ text: String) {
        lock.lock(); latestPartial = text; lastUpdate = Date(); lock.unlock()
    }

    /// Commit a segment's final transcript. Handles both plausible framework
    /// behaviors: a cumulative growing transcript (this final already
    /// contains everything committed so far — replace), or a fresh
    /// per-segment transcript (append as a new chunk).
    func commitFinal(_ text: String) {
        lock.lock()
        let joinedSoFar = committedSegments.joined(separator: " ")
        if joinedSoFar.isEmpty || text.hasPrefix(joinedSoFar) {
            committedSegments = [text]
        } else {
            committedSegments.append(text)
        }
        latestPartial = ""
        lastUpdate = Date()
        lock.unlock()
    }

    func fail(_ error: String) {
        lock.lock()
        guard !finished else { lock.unlock(); return }
        finished = true
        resultError = error
        lock.unlock()
    }

    func markFinishedWithCurrentText() {
        lock.lock(); finished = true; lock.unlock()
    }

    func secondsSinceLastUpdate() -> TimeInterval {
        lock.lock(); defer { lock.unlock() }
        return Date().timeIntervalSince(lastUpdate)
    }
}

let coordinator = RecognitionCoordinator()

debugLog("Starting recognitionTask...")
let task = recognizer.recognitionTask(with: request) { result, error in
    if let error {
        debugLog("recognitionTask callback: error — \(error.localizedDescription)")
        coordinator.fail(error.localizedDescription)
        return
    }
    guard let result else { return }
    let text = result.bestTranscription.formattedString
    if result.isFinal {
        debugLog("recognitionTask callback: FINAL segment — \"\(text)\"")
        coordinator.commitFinal(text)
    } else {
        debugLog("recognitionTask callback: partial — \"\(text)\"")
        coordinator.updatePartial(text)
    }
}
_ = task // keep a reference alive for the duration of the call

let idleThreshold: TimeInterval = 2.0   // no new updates for this long => treat accumulated text as final
let hardTimeout: TimeInterval = 40
let pollInterval: TimeInterval = 0.2
let deadline = Date().addingTimeInterval(hardTimeout)

while !coordinator.isFinished && Date() < deadline {
    // Pump the run loop for a short interval instead of just sleeping/blocking on a
    // semaphore. Some Speech framework result-delivery paths appear to depend on an
    // active run loop on this thread — a plain semaphore/sleep-based wait can leave
    // recognitionTask's callback stuck forever, even though requestAuthorization's
    // callback (delivered off a background queue) fires fine either way.
    RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(pollInterval))

    if !coordinator.isFinished, coordinator.hasAnyText(),
       coordinator.secondsSinceLastUpdate() > idleThreshold {
        debugLog("No recognizer update for \(idleThreshold)s — treating accumulated transcript as final.")
        task.cancel()
        coordinator.markFinishedWithCurrentText()
    }
}

if coordinator.hasAnyText() {
    if let err = coordinator.resultError {
        debugLog("Note: recognizer also reported an error after producing some text: \(err)")
    }
    emit(success: true, text: coordinator.currentText())
} else if let err = coordinator.resultError {
    emit(success: false, error: err)
} else {
    emit(success: false, error: "recognition produced no partial results at all within \(Int(hardTimeout))s — " +
         "the on-device speech model for '\(localeIdentifier)' is likely not downloaded " +
         "(System Settings > Keyboard > Dictation, add the language). Try TALKSY_ASR_FORCE_SERVER=1 to " +
         "test with server-based recognition instead (requires internet).")
}
