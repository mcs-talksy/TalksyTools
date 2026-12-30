#!/bin/bash
# Wraps the built TalksyASR executable in a minimal .app bundle.
#
# Bare command-line binaries (even with an embedded Info.plist via
# -sectcreate) are unreliable with TCC for Speech Recognition on current
# macOS — the permission prompt often just never appears, and
# requestAuthorization's completion handler never fires, which is exactly
# the "hangs with no output" symptom. A real .app bundle is what TCC
# expects and reliably prompts for.
#
# Usage: ./package_app.sh   (run from the TalksyASR/ directory, after
#                             `swift build -c release`)

set -euo pipefail

APP_NAME="TalksyASR"
BUILD_BIN=".build/release/TalksyASR"
APP_DIR="${APP_NAME}.app"

if [ ! -f "$BUILD_BIN" ]; then
    echo "error: $BUILD_BIN not found — run 'swift build -c release' first" >&2
    exit 1
fi

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS"

cp "$BUILD_BIN" "$APP_DIR/Contents/MacOS/$APP_NAME"
cp "Sources/TalksyASR/Info.plist" "$APP_DIR/Contents/Info.plist"

# Ad-hoc sign so macOS treats it as a stable, identifiable app for TCC
# purposes (no paid developer account needed for local use).
codesign --force --deep --sign - "$APP_DIR"

echo "Built $APP_DIR"
echo
echo "First run (grants permission — do this once, interactively, in Terminal):"
echo "  $APP_DIR/Contents/MacOS/$APP_NAME /path/to/some.aiff fr-FR"
echo
echo "If no prompt appears, check System Settings > Privacy & Security > Speech Recognition"
echo
echo "Point talksy_asr_check.py at it with:"
echo "  --recognizer $APP_DIR/Contents/MacOS/$APP_NAME"
