# TalksyASR

A minimal macOS command-line tool that runs Apple's on-device speech
recognizer (`SFSpeechRecognizer`, the same engine behind system Dictation)
against a single audio file and prints the result as JSON. It's the
recognition half of the `talksy_asr_check.py` pipeline.

## Build


```bash
Rename package.swift.txt to package.swift 
Rename Sources/TalksyASR/Info.plist.txt to Sources/TalksyASR/Info.plist

swift build -c release
```

The binary will be at `.build/release/TalksyASR`.

## Grant Speech Recognition permission (one-time)

**Bare `swift build` executables are unreliable with TCC for Speech
Recognition** — often no prompt ever appears and the process just hangs
waiting on the authorization callback that never fires. Use the packaging
script to wrap the binary in a minimal `.app` bundle instead, which TCC
handles consistently:

```bash
./package_app.sh
```

Then run it once, interactively, directly in Terminal (not via the Python
script yet) so you can respond to the permission prompt:

```bash
TalksyASR.app/Contents/MacOS/TalksyASR /path/to/some.aiff fr-FR
```

Point `talksy_asr_check.py` at the bundled binary, not the bare one:

```bash
python3 talksy_asr_check.py fr-FR course.txt --recognizer TalksyASR.app/Contents/MacOS/TalksyASR
```

### If it hangs

`main.swift` now logs to stderr at each stage and times out (20s on the
auth request) instead of hanging forever, so you'll actually see where it's
stuck:

- `NSSpeechRecognitionUsageDescription not found...` → the Info.plist isn't
  being picked up — check you're running the `.app` bundle path, not the
  bare `.build/release/TalksyASR` binary.
- `Authorization callback never fired` → TCC never responded at all. Check
  Console.app, filter by process `TalksyASR`, look for `tccd` denial
  entries — this usually means it needs to be added manually.
- `Authorization status: 1` (`denied`) → you (or a previous run) declined
  the prompt; remove and re-add it in System Settings to get prompted again,
  or run `tccutil reset SpeechRecognition mcs.Talksy.TalksyASR`.

## Usage

```bash
TalksyASR <audio-file-path> <locale-identifier>
```

Example:

```bash
.build/release/TalksyASR ./out.aiff fr-FR
# {"success": true, "text": "bonjour je voudrais un kilo de pommes"}
```

On failure:

```bash
# {"success": false, "error": "recognizer for locale 'xx-XX' is not currently available"}
```

## Notes

- Uses `requiresOnDeviceRecognition = true` when the locale supports it, so
  results are reproducible offline and don't drift with Apple's server-side
  model over time.
- 30-second timeout per file; adjust in `main.swift` if you have unusually
  long exercise audio.
- Locale must be a full identifier Apple's Speech framework recognizes
  (`fr-FR`, `de-DE`, `it-IT`, `es-ES`) — this is the *full* language arg
  passed to `talksy_asr_check.py`, distinct from the two-letter prefix used
  to pick a `say` voice from `VOICE_TABLE`.
