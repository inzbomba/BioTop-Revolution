#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

OS_NAME="$(uname -s 2>/dev/null || echo Unknown)"

# Ensure Homebrew paths on macOS are searched even from minimal Finder/Terminal shells
for extra_dir in /opt/homebrew/bin /usr/local/bin /opt/homebrew/opt/python@3.12/bin /opt/homebrew/opt/python@3.11/bin /usr/local/opt/python@3.12/bin /usr/local/opt/python@3.11/bin; do
  if [ -d "$extra_dir" ] && [[ ":$PATH:" != *":$extra_dir:"* ]]; then
    PATH="$PATH:$extra_dir"
  fi
done
export PATH

WANT_REINSTALL=0
for arg in "$@"; do
  if [ "$arg" = "--reinstall" ]; then
    WANT_REINSTALL=1
  fi
done

VENV_PY="$SCRIPT_DIR/.venv/bin/python"
if [ "$WANT_REINSTALL" -eq 0 ] && [ -x "$VENV_PY" ]; then
  if "$VENV_PY" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
    exec "$VENV_PY" "$SCRIPT_DIR/start.py" "$@"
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
  elif "$PY_BIN" -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 15) else 1)" >/dev/null 2>&1; then
    NEEDS_PY312=1
    PY_VER_MAC="$("$PY_BIN" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo '3.15+')"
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
fi

exec "$PY_BIN" "$SCRIPT_DIR/start.py" "$@"
