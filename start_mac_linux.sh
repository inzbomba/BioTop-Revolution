#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

OS_NAME="$(uname -s 2>/dev/null || echo Unknown)"

if [ -t 1 ]; then
  C_EMERALD=$'\033[1;32m'
  C_CYAN=$'\033[0;36m'
  C_DIM=$'\033[2m'
  C_RESET=$'\033[0m'
else
  C_EMERALD=""
  C_CYAN=""
  C_DIM=""
  C_RESET=""
fi

_print_banner() {
  printf '%s' "$C_CYAN"
  echo "  ╔══════════════════════════════════════════════════════╗"
  printf '  ║   %sBioTop Studio%s — 3D Bionic Topology Optimization    ║\n' "$C_EMERALD" "$C_CYAN"
  echo "  ╚══════════════════════════════════════════════════════╝"
  printf '%s' "$C_RESET"
}

_read_app_version() {
  local pyproj="$SCRIPT_DIR/pyproject.toml"
  if [ -f "$pyproj" ]; then
    local ver
    ver="$(grep -E '^[[:space:]]*version[[:space:]]*=' "$pyproj" | head -n 1 | sed -E 's/.*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/' || true)"
    if [ -n "$ver" ]; then
      printf '%s\n' "$ver"
      return 0
    fi
  fi
  printf '%s\n' "1.0.0"
}

_install_desktop_icon() {
  local icon_svg="$SCRIPT_DIR/assets/icons/biotop.svg"
  local icon_png="$SCRIPT_DIR/assets/icons/biotop_512.png"
  local icon_icns="$SCRIPT_DIR/assets/icons/biotop.icns"
  local app_ver
  app_ver="$(_read_app_version)"
  [ -f "$icon_png" ] || icon_png="$SCRIPT_DIR/assets/icons/biotop.png"

  if [ "$OS_NAME" = "Darwin" ]; then
    local app_dir="$HOME/Applications/BioTop Studio.app"
    local macos_dir="$app_dir/Contents/MacOS"
    local res_dir="$app_dir/Contents/Resources"
    mkdir -p "$macos_dir" "$res_dir"
    if [ -f "$icon_icns" ]; then
      cp "$icon_icns" "$res_dir/biotop.icns"
    elif [ -f "$icon_png" ]; then
      cp "$icon_png" "$res_dir/biotop.png"
    fi

    cat > "$app_dir/Contents/Info.plist" <<PLIST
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
  <string>${app_ver}</string>
  <key>CFBundleVersion</key>
  <string>${app_ver}</string>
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

    cat > "$macos_dir/BioTopStudio" <<LAUNCHER
#!/usr/bin/env bash
APP_DIR="$SCRIPT_DIR"
osascript - "\$APP_DIR" <<'OSA'
on run argv
  set targetDir to item 1 of argv
  tell application "Terminal"
    do script ("cd " & quoted form of targetDir & " && ./start_mac_linux.sh")
    activate
  end tell
end run
OSA
LAUNCHER
    chmod +x "$macos_dir/BioTopStudio"
    echo "${C_EMERALD}[BioTopo OK]${C_RESET} Created macOS App bundle with icon: $app_dir"
  else
    local apps_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    local desktop_file="$apps_dir/biotop-studio.desktop"
    local icon_path="$icon_svg"
    if [ ! -f "$icon_path" ]; then
      icon_path="$icon_png"
    fi
    mkdir -p "$apps_dir"
    cat > "$desktop_file" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=BioTop Studio
Comment=3D Bionic Design & Topology Optimization
Exec="$SCRIPT_DIR/start_mac_linux.sh"
Path=$SCRIPT_DIR
Icon=$icon_path
Terminal=true
Categories=Science;Engineering;Graphics;
StartupNotify=true
DESKTOP
    chmod +x "$desktop_file"
    echo "${C_EMERALD}[BioTopo OK]${C_RESET} Created Linux application launcher with icon: $desktop_file"

    if [ -d "$HOME/Desktop" ]; then
      local desk_shortcut="$HOME/Desktop/BioTop Studio.desktop"
      cp "$desktop_file" "$desk_shortcut"
      chmod +x "$desk_shortcut"
      if command -v gio >/dev/null 2>&1; then
        gio set "$desk_shortcut" metadata::trusted true >/dev/null 2>&1 || true
      fi
      echo "${C_EMERALD}[BioTopo OK]${C_RESET} Created Desktop shortcut: $desk_shortcut"
    fi
  fi
}

# Ensure Homebrew paths on macOS are searched even from minimal Finder/Terminal shells
for extra_dir in /opt/homebrew/bin /usr/local/bin /opt/homebrew/opt/python@3.12/bin /opt/homebrew/opt/python@3.11/bin /usr/local/opt/python@3.12/bin /usr/local/opt/python@3.11/bin; do
  if [ -d "$extra_dir" ] && [[ ":$PATH:" != *":$extra_dir:"* ]]; then
    PATH="$PATH:$extra_dir"
  fi
done
export PATH

WANT_REINSTALL=0
WANT_DOCTOR=0
WANT_INSTALL_DESKTOP=0
PASS_ARGS=()
for arg in "$@"; do
  case "$arg" in
    --reinstall)
      WANT_REINSTALL=1
      PASS_ARGS+=("$arg")
      ;;
    --doctor)
      WANT_DOCTOR=1
      PASS_ARGS+=("$arg")
      ;;
    --install-desktop)
      WANT_INSTALL_DESKTOP=1
      ;;
    --uninstall)
      exec "$SCRIPT_DIR/install_mac_linux.sh" --uninstall
      ;;
    *)
      PASS_ARGS+=("$arg")
      ;;
  esac
done

if [ "$WANT_INSTALL_DESKTOP" -eq 1 ]; then
  _print_banner
  _install_desktop_icon
  exit 0
fi

if [ "$WANT_DOCTOR" -eq 0 ] && [ -t 1 ]; then
  _print_banner
fi

VENV_PY="$SCRIPT_DIR/.venv/bin/python"
if [ -n "${BIOTOPO_VENV_DIR:-}" ] && [ -x "${BIOTOPO_VENV_DIR}/bin/python" ]; then
  VENV_PY="${BIOTOPO_VENV_DIR}/bin/python"
elif [ -f "$(dirname "$SCRIPT_DIR")/install_manifest.json" ] && [ -x "$(dirname "$SCRIPT_DIR")/.venv/bin/python" ]; then
  VENV_PY="$(dirname "$SCRIPT_DIR")/.venv/bin/python"
fi
if [ "$WANT_REINSTALL" -eq 0 ] && [ -x "$VENV_PY" ]; then
  if "$VENV_PY" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
    exec "$VENV_PY" "$SCRIPT_DIR/start.py" "${PASS_ARGS[@]+"${PASS_ARGS[@]}"}"
  fi
fi

_is_preferred_python() {
  "$1" -c "import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 14) else 1)" >/dev/null 2>&1
}

_is_supported_python() {
  "$1" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1
}

_find_preferred_python() {
  local cand resolved
  for cand in python3.12 python3.11 python3.13 python3.10; do
    resolved="$(command -v "$cand" 2>/dev/null || true)"
    if [ -n "$resolved" ] && _is_preferred_python "$resolved"; then
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  return 1
}

_find_fallback_python() {
  local cand resolved
  for cand in python3 python; do
    resolved="$(command -v "$cand" 2>/dev/null || true)"
    if [ -n "$resolved" ] && _is_supported_python "$resolved"; then
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  return 1
}

PY_BIN=""
if PY_BIN="$(_find_preferred_python)"; then
  :
else
  PY_BIN="$(_find_fallback_python || true)"
fi

if [ "$OS_NAME" = "Darwin" ]; then
  NEEDS_PY312=0
  if [ -z "$PY_BIN" ]; then
    NEEDS_PY312=1
  elif "$PY_BIN" -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 14) else 1)" >/dev/null 2>&1; then
    NEEDS_PY312=1
    PY_VER_MAC="$("$PY_BIN" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo '3.14+')"
    echo "[BioTopo NOTE] Detected Python $PY_VER_MAC on macOS." >&2
    echo "[BioTopo NOTE] Scientific wheels (scikit-image, manifold3d, pyamg) work best on Python 3.12 (no Xcode build required)." >&2
  fi

  if [ "$NEEDS_PY312" -eq 1 ]; then
    if command -v brew >/dev/null 2>&1 && [ -t 0 ]; then
      printf '[BioTopo] Install Python 3.12 via Homebrew (brew install python@3.12)? [Y/n] ' >&2
      read -r ans || ans=""
      case "${ans:-Y}" in
        [Yy]*|"")
          brew install python@3.12
          for brew_bin in /opt/homebrew/opt/python@3.12/bin /usr/local/opt/python@3.12/bin; do
            if [ -d "$brew_bin" ] && [[ ":$PATH:" != *":$brew_bin:"* ]]; then
              PATH="$brew_bin:$PATH"
            fi
          done
          export PATH
          if NEW_PY="$(_find_preferred_python)"; then
            PY_BIN="$NEW_PY"
          fi
          ;;
      esac
    elif [ -z "$PY_BIN" ]; then
      echo "[BioTopo ERROR] Python 3.10+ not found on macOS." >&2
      echo "Install Python 3.12 with Homebrew:  brew install python@3.12" >&2
      echo "Or download from: https://www.python.org/downloads/" >&2
      exit 1
    else
      echo "[BioTopo TIP] Recommended: brew install python@3.12" >&2
    fi
  fi
fi

if [ -z "$PY_BIN" ]; then
  echo "[BioTopo ERROR] Python 3.10+ not found (recommended: Python 3.11 or 3.12)." >&2
  if [ "$OS_NAME" = "Darwin" ]; then
    echo "Install via Homebrew: brew install python@3.12" >&2
  else
    echo "Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv python3-pip" >&2
    echo "Fedora/RHEL  : sudo dnf install -y python3 python3-pip" >&2
    echo "Arch Linux   : sudo pacman -S python python-pip" >&2
  fi
  exit 1
fi

if [ "$WANT_REINSTALL" -eq 1 ] || [ ! -x "$VENV_PY" ]; then
  if ! "$PY_BIN" -c "import venv, ensurepip" >/dev/null 2>&1; then
    echo "[BioTopo ERROR] Python ($PY_BIN) is missing the 'venv' / 'ensurepip' module." >&2
    if [ "$OS_NAME" = "Darwin" ]; then
      echo "Install a complete Python 3.12 via Homebrew: brew install python@3.12" >&2
    else
      PY_MM="$("$PY_BIN" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo '3')"
      echo "Ubuntu/Debian: sudo apt update && sudo apt install -y python${PY_MM}-venv python3-venv" >&2
      echo "Fedora/RHEL  : sudo dnf install -y python3" >&2
      echo "Arch Linux   : sudo pacman -S python" >&2
    fi
    exit 1
  fi

  if [ "$WANT_DOCTOR" -eq 0 ] && [ -t 0 ]; then
    printf '[BioTopo] Create Desktop / App Launcher shortcut with BioTop icon? [Y/n] ' >&2
    read -r sc_ans || sc_ans=""
    case "${sc_ans:-Y}" in
      [Yy]*|"")
        _install_desktop_icon
        ;;
    esac
  fi
fi

exec "$PY_BIN" "$SCRIPT_DIR/start.py" "${PASS_ARGS[@]+"${PASS_ARGS[@]}"}"
