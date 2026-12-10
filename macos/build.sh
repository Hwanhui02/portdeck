#!/bin/bash
# Builds portdeck.app (menu bar app) next to this script's parent folder.
# Needs Xcode Command Line Tools: xcode-select --install
set -euo pipefail
cd "$(dirname "$0")/.."
APP=build/portdeck.app
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -o "$APP/Contents/MacOS/portdeck" macos/main.swift
cp portdeck.py "$APP/Contents/Resources/"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>portdeck</string>
  <key>CFBundleIdentifier</key><string>io.github.portdeck</string>
  <key>CFBundleExecutable</key><string>portdeck</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.5.0</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSAppleEventsUsageDescription</key><string>portdeck brings an already open tab of your server to the front instead of opening a new one.</string>
</dict></plist>
EOF
codesign --force --sign - "$APP"  # ad-hoc signature so macOS will run it locally
echo "built $APP  ->  move it to /Applications and open it"
