#!/usr/bin/env bash
# Build macOS drag-and-drop .dmg containing BioTop Studio.app (with biotop.icns) and Uninstaller.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

_read_app_version() {
  local pyproj="$ROOT_DIR/pyproject.toml"
  if [ -f "$pyproj" ]; then
    local ver
    ver="$(grep -E '^[[:space:]]*version[[:space:]]*=' "$pyproj" | head -n 1 | sed -E 's/.*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/' || true)"
    if [ -n "$ver" ]; then
      printf '%s\n' "$ver"
      return 0
    fi
  fi
  printf '%s\n' "1.1.1"
}

APP_VERSION="$(_read_app_version)"
OUT_DIR="${1:-$ROOT_DIR/dist}"
mkdir -p "$OUT_DIR"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT

APP_BUNDLE="$STAGE_DIR/BioTop Studio.app"
MACOS_DIR="$APP_BUNDLE/Contents/MacOS"
RES_DIR="$APP_BUNDLE/Contents/Resources"
PAYLOAD_DIR="$RES_DIR/app"

mkdir -p "$MACOS_DIR" "$PAYLOAD_DIR"

if [ -f "$ROOT_DIR/assets/icons/biotop.icns" ]; then
  cp "$ROOT_DIR/assets/icons/biotop.icns" "$RES_DIR/biotop.icns"
elif [ -f "$ROOT_DIR/assets/icons/biotop_512.png" ]; then
  cp "$ROOT_DIR/assets/icons/biotop_512.png" "$RES_DIR/biotop.png"
fi

rsync -a \
  --exclude='.git/' \
  --exclude='.venv/' \
  --exclude='venv/' \
  --exclude='workspace/' \
  --exclude='dist/' \
  --exclude='__pycache__/' \
  --exclude='.pytest_cache/' \
  --exclude='.env' \
  --exclude='.env.*' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  "$ROOT_DIR/" "$PAYLOAD_DIR/"

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>BioTop Studio</string>
  <key>CFBundleDisplayName</key>
  <string>BioTop Studio</string>
  <key>CFBundleIdentifier</key>
  <string>tech.quantumidea.biotopstudio</string>
  <key>CFBundleShortVersionString</key>
  <string>${APP_VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${APP_VERSION}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>BioTopStudio</string>
  <key>CFBundleIconFile</key>
  <string>biotop</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

cat > "$MACOS_DIR/BioTopStudio" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail
BUNDLE_RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
PAYLOAD_APP="$BUNDLE_RES/app"
INSTALL_ROOT="$HOME/Library/Application Support/BioTopStudio"
APP_DIR="$INSTALL_ROOT/app"
MANIFEST="$INSTALL_ROOT/install_manifest.json"
BUNDLE_VER="$(grep -E '^[[:space:]]*version[[:space:]]*=' "$PAYLOAD_APP/pyproject.toml" | head -n 1 | sed -E 's/.*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/' || echo '1.1.1')"
INSTALLED_VER=""
if [ -f "$MANIFEST" ]; then
  INSTALLED_VER="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$MANIFEST" | head -n 1 || true)"
fi

if [ ! -f "$APP_DIR/start.py" ] || [ "$INSTALLED_VER" != "$BUNDLE_VER" ]; then
  osascript - "$PAYLOAD_APP" <<'OSA'
on run argv
  set payloadDir to item 1 of argv
  tell application "Terminal"
    do script ("bash " & quoted form of (payloadDir & "/install_mac_linux.sh") & " --yes --no-shortcut")
    activate
  end tell
end run
OSA
else
  osascript - "$APP_DIR" <<'OSA'
on run argv
  set targetDir to item 1 of argv
  tell application "Terminal"
    do script ("cd " & quoted form of targetDir & " && ./start_mac_linux.sh")
    activate
  end tell
end run
OSA
fi
LAUNCHER
chmod +x "$MACOS_DIR/BioTopStudio"

cat > "$STAGE_DIR/Uninstall BioTop Studio.command" <<'UNINSTALLER'
#!/usr/bin/env bash
set -euo pipefail
APP_INSTALLER="$HOME/Library/Application Support/BioTopStudio/app/install_mac_linux.sh"
if [ -f "$APP_INSTALLER" ]; then
  exec bash "$APP_INSTALLER" --uninstall
else
  rm -rf "/Applications/BioTop Studio.app" "$HOME/Applications/BioTop Studio.app" "$HOME/Library/Application Support/BioTopStudio"
  echo "BioTop Studio removed. Projects in ~/Documents/BioTopStudio were preserved."
fi
UNINSTALLER
chmod +x "$STAGE_DIR/Uninstall BioTop Studio.command"

ln -s /Applications "$STAGE_DIR/Applications"

DMG_PATH="$OUT_DIR/BioTopStudio-${APP_VERSION}-macos.dmg"
rm -f "$DMG_PATH"

if command -v hdiutil >/dev/null 2>&1; then
  hdiutil create -volname "BioTop Studio ${APP_VERSION}" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH"
  echo "Built macOS DMG: $DMG_PATH"
else
  TAR_PATH="$OUT_DIR/BioTopStudio-${APP_VERSION}-macos-app.tar.gz"
  tar -C "$STAGE_DIR" -czf "$TAR_PATH" "BioTop Studio.app" "Uninstall BioTop Studio.command"
  echo "hdiutil not available (non-macOS host); built archive instead: $TAR_PATH"
fi
