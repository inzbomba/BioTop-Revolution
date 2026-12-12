#!/usr/bin/env bash
# Build Debian/Ubuntu .deb package for BioTop Studio (multi-user safe: /opt/biotop-studio + per-user ~/.local/share/BioTopStudio).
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

PKG_ROOT="$(mktemp -d)"
trap 'rm -rf "$PKG_ROOT"' EXIT

OPT_DIR="$PKG_ROOT/opt/biotop-studio"
BIN_DIR="$PKG_ROOT/usr/bin"
APPS_DIR="$PKG_ROOT/usr/share/applications"
ICON_512_DIR="$PKG_ROOT/usr/share/icons/hicolor/512x512/apps"
ICON_SVG_DIR="$PKG_ROOT/usr/share/icons/hicolor/scalable/apps"
DEBIAN_DIR="$PKG_ROOT/DEBIAN"

mkdir -p "$OPT_DIR" "$BIN_DIR" "$APPS_DIR" "$ICON_512_DIR" "$ICON_SVG_DIR" "$DEBIAN_DIR"

rsync -a \
  --exclude='.git/' \
  --exclude='.venv/' \
  --exclude='venv/' \
  --exclude='workspace/' \
  --exclude='dist/' \
  --exclude='__pycache__/' \
  --exclude='.pytest_cache/' \
  --exclude='.mypy_cache/' \
  --exclude='.ruff_cache/' \
  --exclude='.env' \
  --exclude='.env.*' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  "$ROOT_DIR/" "$OPT_DIR/"

if [ -f "$ROOT_DIR/assets/icons/biotop_512.png" ]; then
  cp "$ROOT_DIR/assets/icons/biotop_512.png" "$ICON_512_DIR/biotop-studio.png"
elif [ -f "$ROOT_DIR/assets/icons/biotop.png" ]; then
  cp "$ROOT_DIR/assets/icons/biotop.png" "$ICON_512_DIR/biotop-studio.png"
fi

if [ -f "$ROOT_DIR/assets/icons/biotop.svg" ]; then
  cp "$ROOT_DIR/assets/icons/biotop.svg" "$ICON_SVG_DIR/biotop-studio.svg"
fi

cat > "$BIN_DIR/biotop-studio" <<'WRAPPER'
#!/usr/bin/env bash
set -euo pipefail
DATA_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/BioTopStudio"
DOCS_ROOT="${XDG_DOCUMENTS_DIR:-$HOME/Documents}/BioTopStudio"
mkdir -p "$DATA_ROOT" "$DOCS_ROOT"
export BIOTOPO_VENV_DIR="${BIOTOPO_VENV_DIR:-$DATA_ROOT/.venv}"
export BIOTOPO_WORKSPACE_DIR="${BIOTOPO_WORKSPACE_DIR:-$DOCS_ROOT}"
export BIOTOPO_ENV_FILE="${BIOTOPO_ENV_FILE:-$DATA_ROOT/.env}"
exec /opt/biotop-studio/start_mac_linux.sh "$@"
WRAPPER
chmod 0755 "$BIN_DIR/biotop-studio"

cat > "$APPS_DIR/biotop-studio.desktop" <<'DESKTOP'
[Desktop Entry]
Version=1.0
Type=Application
Name=BioTop Studio
GenericName=Bionic 3D CAD & Topology Optimization
Comment=3D Bionic Design & Topology Optimization
Exec=/usr/bin/biotop-studio
Icon=biotop-studio
Terminal=true
Categories=Science;Engineering;Graphics;3DGraphics;
StartupNotify=true
Actions=OpenProjects;Doctor;

[Desktop Action OpenProjects]
Name=Open Projects Folder
Exec=sh -c 'xdg-open "${XDG_DOCUMENTS_DIR:-$HOME/Documents}/BioTopStudio"'

[Desktop Action Doctor]
Name=Environment Diagnostics
Exec=/usr/bin/biotop-studio --doctor
DESKTOP
chmod 0644 "$APPS_DIR/biotop-studio.desktop"

cat > "$DEBIAN_DIR/control" <<CONTROL
Package: biotop-studio
Version: ${APP_VERSION}
Section: science
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-venv, python3-pip
Maintainer: BioTop Studio <opensource@quantumidea.tech>
Homepage: https://github.com/inzbomba/BioTop-Revolution
Description: BioTop Studio - AI & Biomimetic 3D Topology Optimization
 BioTop Studio is an interactive 3D bionic engineering, topology optimization,
 formwork generation, and 3D-printability studio with Web UI and AI Copilot.
CONTROL

cat > "$DEBIAN_DIR/postinst" <<'POSTINST'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
exit 0
POSTINST
chmod 0755 "$DEBIAN_DIR/postinst"

cat > "$DEBIAN_DIR/prerm" <<'PRERM'
#!/bin/sh
set -e
# User projects in ~/Documents/BioTopStudio and per-user .venv are intentionally preserved.
exit 0
PRERM
chmod 0755 "$DEBIAN_DIR/prerm"

DEB_PATH="$OUT_DIR/biotop-studio_${APP_VERSION}_all.deb"
rm -f "$DEB_PATH"

if command -v dpkg-deb >/dev/null 2>&1; then
  dpkg-deb --build --root-owner-group "$PKG_ROOT" "$DEB_PATH"
  echo "Built Debian package: $DEB_PATH"
else
  echo "dpkg-deb is not installed on this host." >&2
  exit 1
fi
