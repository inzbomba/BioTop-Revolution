#!/usr/bin/env bash
# Aesthetic bilingual (PL / EN) installer, updater, and uninstaller for BioTop Studio (Linux & macOS).
# Compatible with macOS default Bash 3.2+ and Linux Bash 4+.
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS_NAME="$(uname -s 2>/dev/null || echo Unknown)"

if [ -t 1 ]; then
  C_EMERALD=$'\033[1;32m'
  C_CYAN=$'\033[0;36m'
  C_YELLOW=$'\033[1;33m'
  C_RED=$'\033[1;31m'
  C_DIM=$'\033[2m'
  C_RESET=$'\033[0m'
else
  C_EMERALD=""
  C_CYAN=""
  C_YELLOW=""
  C_RED=""
  C_DIM=""
  C_RESET=""
fi

_read_app_version() {
  local pyproj="$SOURCE_DIR/pyproject.toml"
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

APP_VERSION="$(_read_app_version)"
GITHUB_REPO="${BIOTOPO_GITHUB_REPO:-inzbomba/BioTop-Revolution}"

# Defaults
MODE="install"
LANG_REQ="auto"
YES_FLAG=0
CLI_FLAG=0
NO_SHORTCUT=0
NO_LAUNCH=0
REINSTALL=0
SKIP_VENV=0
KEEP_PROJECTS=1
CUSTOM_INSTALL_DIR=""
CUSTOM_WORKSPACE_DIR=""
PASS_ARGS=()

while [ "$#" -gt 0 ]; do
  case "$1" in
    --install)
      MODE="install"
      ;;
    --update)
      MODE="update"
      ;;
    --uninstall)
      MODE="uninstall"
      ;;
    --reinstall|--repair)
      REINSTALL=1
      ;;
    --yes|-y)
      YES_FLAG=1
      ;;
    --cli)
      CLI_FLAG=1
      ;;
    --no-shortcut)
      NO_SHORTCUT=1
      ;;
    --no-launch)
      NO_LAUNCH=1
      ;;
    --keep-projects)
      KEEP_PROJECTS=1
      ;;
    --remove-projects)
      KEEP_PROJECTS=0
      ;;
    --skip-venv)
      SKIP_VENV=1
      ;;
    --lang)
      shift
      LANG_REQ="${1:-auto}"
      ;;
    --lang=*)
      LANG_REQ="${1#*=}"
      ;;
    --install-dir)
      shift
      CUSTOM_INSTALL_DIR="${1:-}"
      ;;
    --install-dir=*)
      CUSTOM_INSTALL_DIR="${1#*=}"
      ;;
    --workspace-dir)
      shift
      CUSTOM_WORKSPACE_DIR="${1:-}"
      ;;
    --workspace-dir=*)
      CUSTOM_WORKSPACE_DIR="${1#*=}"
      ;;
    -h|--help)
      cat <<HELP
BioTop Studio v$APP_VERSION — Installer / Updater / Uninstaller (Linux & macOS)

Usage:
  ./install_mac_linux.sh [OPTIONS]

Options:
  --install              Install or upgrade BioTop Studio (default)
  --update               Upgrade application files preserving projects & .env
  --uninstall            Uninstall BioTop Studio (preserves projects by default)
  --reinstall            Force clean rebuild of .venv
  --keep-projects        Preserve user projects directory on uninstall (default)
  --remove-projects      Also remove user projects directory on uninstall
  --install-dir <DIR>    Override application install directory
  --workspace-dir <DIR>  Override user projects directory
  --no-shortcut          Skip desktop / menu shortcut creation
  --no-launch            Do not launch BioTop Studio after installation
  --yes, -y              Non-interactive confirmation
  --cli                  Force terminal UI instead of Zenity/AppleScript dialogs
  --lang <auto|pl|en>    Select language
HELP
      exit 0
      ;;
    *)
      PASS_ARGS+=("$1")
      ;;
  esac
  shift
done

_resolve_lang() {
  local req
  req="$(printf '%s' "$LANG_REQ" | tr '[:upper:]' '[:lower:]')"
  if [ "$req" = "pl" ] || [ "$req" = "en" ]; then
    printf '%s\n' "$req"
    return 0
  fi
  local env_l="${BIOTOPO_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}"
  env_l="$(printf '%s' "$env_l" | tr '[:upper:]' '[:lower:]')"
  case "$env_l" in
    pl*) printf 'pl\n' ;;
    *) printf 'en\n' ;;
  esac
}

UI_LANG="$(_resolve_lang)"

_msg() {
  local key="$1"
  if [ "$UI_LANG" = "pl" ]; then
    case "$key" in
      title) printf 'BioTop Studio v%s — Instalator (%s)' "$APP_VERSION" "$OS_NAME" ;;
      subtitle) printf 'Bioniczne Projektowanie 3D & Optymalizacja Topologiczna' ;;
      install_dir_lbl) printf 'Katalog aplikacji' ;;
      projects_dir_lbl) printf 'Projekty użytkownika' ;;
      already_installed) printf 'Wykryto istniejącą instalację v%s -> Nowa wersja v%s' "${2:-?}" "$APP_VERSION" ;;
      fresh_install) printf 'Nowa instalacja BioTop Studio v%s' "$APP_VERSION" ;;
      gui_prompt_installed) printf 'BioTop Studio (zainstalowano v%s) — Nowa wersja v%s.\nWybierz akcję:' "${2:-?}" "$APP_VERSION" ;;
      gui_prompt_new) printf 'Zainstalować BioTop Studio v%s?\n\nAplikacja: %s\nProjekty: %s' "$APP_VERSION" "$INSTALL_ROOT" "$USER_WORKSPACE_ROOT" ;;
      act_install) printf 'Zainstaluj' ;;
      act_update) printf 'Zaktualizuj (zachowaj projekty)' ;;
      act_repair) printf 'Napraw / odbuduj .venv' ;;
      act_uninstall) printf 'Odinstaluj BioTop Studio' ;;
      act_cancel) printf 'Anuluj' ;;
      stopping_proc) printf 'Zatrzymywanie uruchomionej instancji BioTop Studio...' ;;
      copying_app) printf '[1/4] Kopiowanie plików aplikacji do %s...' "$APP_DIR" ;;
      checking_py) printf '[2/4] Sprawdzanie kompatybilnego Pythona (3.10 - 3.13)...' ;;
      preparing_venv) printf '[3/4] Przygotowanie środowiska .venv (%s)...' "$VENV_DIR" ;;
      creating_shortcuts) printf '[4/4] Tworzenie skrótów i ikon aplikacji...' ;;
      done_install) printf 'Instalacja / aktualizacja BioTop Studio v%s zakończona pomyślnie!' "$APP_VERSION" ;;
      confirm_uninstall) printf 'Czy na pewno chcesz odinstalować BioTop Studio z %s?' "$INSTALL_ROOT" ;;
      ask_keep_projects) printf 'Czy zachować Twoje projekty w %s? [T/n] ' "$USER_WORKSPACE_ROOT" ;;
      uninstalling) printf 'Usuwanie BioTop Studio...' ;;
      kept_projects) printf 'Projekty użytkownika zostały bezpiecznie zachowane w: %s' "$USER_WORKSPACE_ROOT" ;;
      removed_projects) printf 'Usunięto katalog projektów: %s' "$USER_WORKSPACE_ROOT" ;;
      done_uninstall) printf 'BioTop Studio zostało całkowicie odinstalowane.' ;;
      ask_launch) printf 'Uruchomić BioTop Studio teraz? [T/n] ' ;;
      aborted) printf 'Przerwano przez użytkownika.' ;;
      *) printf '%s' "$key" ;;
    esac
  else
    case "$key" in
      title) printf 'BioTop Studio v%s — Installer (%s)' "$APP_VERSION" "$OS_NAME" ;;
      subtitle) printf '3D Bionic Design & Topology Optimization' ;;
      install_dir_lbl) printf 'App directory' ;;
      projects_dir_lbl) printf 'User projects' ;;
      already_installed) printf 'Detected existing installation v%s -> New version v%s' "${2:-?}" "$APP_VERSION" ;;
      fresh_install) printf 'Fresh install of BioTop Studio v%s' "$APP_VERSION" ;;
      gui_prompt_installed) printf 'BioTop Studio (installed v%s) — New version v%s.\nChoose an action:' "${2:-?}" "$APP_VERSION" ;;
      gui_prompt_new) printf 'Install BioTop Studio v%s?\n\nApp: %s\nProjects: %s' "$APP_VERSION" "$INSTALL_ROOT" "$USER_WORKSPACE_ROOT" ;;
      act_install) printf 'Install' ;;
      act_update) printf 'Update (keep projects)' ;;
      act_repair) printf 'Repair / rebuild .venv' ;;
      act_uninstall) printf 'Uninstall BioTop Studio' ;;
      act_cancel) printf 'Cancel' ;;
      stopping_proc) printf 'Stopping running BioTop Studio instance...' ;;
      copying_app) printf '[1/4] Copying application files to %s...' "$APP_DIR" ;;
      checking_py) printf '[2/4] Checking for compatible Python (3.10 - 3.13)...' ;;
      preparing_venv) printf '[3/4] Preparing virtual environment (%s)...' "$VENV_DIR" ;;
      creating_shortcuts) printf '[4/4] Installing desktop shortcuts & application icons...' ;;
      done_install) printf 'BioTop Studio v%s install / update completed successfully!' "$APP_VERSION" ;;
      confirm_uninstall) printf 'Are you sure you want to uninstall BioTop Studio from %s?' "$INSTALL_ROOT" ;;
      ask_keep_projects) printf 'Keep your projects in %s? [Y/n] ' "$USER_WORKSPACE_ROOT" ;;
      uninstalling) printf 'Uninstalling BioTop Studio...' ;;
      kept_projects) printf 'Your projects were safely preserved in: %s' "$USER_WORKSPACE_ROOT" ;;
      removed_projects) printf 'Removed projects directory: %s' "$USER_WORKSPACE_ROOT" ;;
      done_uninstall) printf 'BioTop Studio has been completely uninstalled.' ;;
      ask_launch) printf 'Launch BioTop Studio now? [Y/n] ' ;;
      aborted) printf 'Cancelled by user.' ;;
      *) printf '%s' "$key" ;;
    esac
  fi
}

# Resolve standard OS paths
if [ -n "$CUSTOM_INSTALL_DIR" ]; then
  INSTALL_ROOT="$CUSTOM_INSTALL_DIR"
elif [ -f "$(dirname "$SOURCE_DIR")/install_manifest.json" ]; then
  INSTALL_ROOT="$(dirname "$SOURCE_DIR")"
elif [ "$OS_NAME" = "Darwin" ]; then
  INSTALL_ROOT="$HOME/Library/Application Support/BioTopStudio"
else
  INSTALL_ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/BioTopStudio"
fi

if [ -n "$CUSTOM_WORKSPACE_DIR" ]; then
  USER_WORKSPACE_ROOT="$CUSTOM_WORKSPACE_DIR"
elif [ -f "$INSTALL_ROOT/install_manifest.json" ]; then
  USER_WORKSPACE_ROOT="$(sed -n 's/.*"workspace_dir"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$INSTALL_ROOT/install_manifest.json" | head -n 1 || true)"
fi

if [ -z "${USER_WORKSPACE_ROOT:-}" ]; then
  if [ "$OS_NAME" = "Darwin" ]; then
    USER_WORKSPACE_ROOT="$HOME/Documents/BioTopStudio"
  else
    USER_WORKSPACE_ROOT="${XDG_DOCUMENTS_DIR:-$HOME/Documents}/BioTopStudio"
  fi
fi

APP_DIR="$INSTALL_ROOT/app"
VENV_DIR="$INSTALL_ROOT/.venv"
MANIFEST_PATH="$INSTALL_ROOT/install_manifest.json"
ENV_FILE="$INSTALL_ROOT/.env"
PID_FILE="$INSTALL_ROOT/biotop.pid"

IS_INSTALLED=0
INSTALLED_VER=""
if [ -f "$MANIFEST_PATH" ]; then
  IS_INSTALLED=1
  INSTALLED_VER="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$MANIFEST_PATH" | head -n 1 || true)"
elif [ -d "$APP_DIR" ] && [ -f "$APP_DIR/start.py" ]; then
  IS_INSTALLED=1
fi

if [ "$MODE" = "install" ] && [ "$IS_INSTALLED" -eq 1 ]; then
  MODE="update"
fi

# Augment PATH for Homebrew / local bins
for extra_dir in /opt/homebrew/bin /usr/local/bin /opt/homebrew/opt/python@3.12/bin /opt/homebrew/opt/python@3.11/bin /usr/local/opt/python@3.12/bin /usr/local/opt/python@3.11/bin; do
  if [ -d "$extra_dir" ] && [[ ":$PATH:" != *":$extra_dir:"* ]]; then
    PATH="$PATH:$extra_dir"
  fi
done
export PATH

_print_banner() {
  printf '%s' "$C_CYAN"
  echo "  ╔══════════════════════════════════════════════════════════════╗"
  printf '  ║   %sBioTop Studio v%s%s — 3D Bionic Topology Optimization        ║\n' "$C_EMERALD" "$APP_VERSION" "$C_CYAN"
  echo "  ╚══════════════════════════════════════════════════════════════╝"
  printf '%s' "$C_RESET"
  echo "  ${C_DIM}$(_msg install_dir_lbl): $APP_DIR${C_RESET}"
  echo "  ${C_DIM}$(_msg projects_dir_lbl): $USER_WORKSPACE_ROOT${C_RESET}"
  if [ "$IS_INSTALLED" -eq 1 ]; then
    echo "  ${C_CYAN}$(_msg already_installed "$INSTALLED_VER")${C_RESET}"
  else
    echo "  ${C_CYAN}$(_msg fresh_install)${C_RESET}"
  fi
  echo ""
}

_stop_running_instance() {
  if [ -f "$PID_FILE" ]; then
    local pid
    pid="$(tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      echo "${C_YELLOW}$(_msg stopping_proc)${C_RESET}"
      kill "$pid" 2>/dev/null || true
      sleep 1
      if kill -0 "$pid" 2>/dev/null; then
        kill -9 "$pid" 2>/dev/null || true
      fi
    fi
    rm -f "$PID_FILE"
  fi
}

_copy_app_tree() {
  local src_norm dst_norm
  src_norm="$(cd "$SOURCE_DIR" && pwd)"
  mkdir -p "$APP_DIR"
  dst_norm="$(cd "$APP_DIR" && pwd)"
  if [ "$src_norm" = "$dst_norm" ]; then
    return 0
  fi

  mkdir -p "$USER_WORKSPACE_ROOT"

  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete \
      --exclude='.git/' \
      --exclude='.venv/' \
      --exclude='venv/' \
      --exclude='workspace/' \
      --exclude='.env' \
      --exclude='__pycache__/' \
      --exclude='.pytest_cache/' \
      --exclude='.mypy_cache/' \
      --exclude='.ruff_cache/' \
      --exclude='dist/' \
      --exclude='biotop.pid' \
      "$src_norm/" "$dst_norm/"
  else
    # Clean destination and tar-pipe excluding runtime dirs
    find "$dst_norm" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    tar -C "$src_norm" \
      --exclude='.git' \
      --exclude='.venv' \
      --exclude='venv' \
      --exclude='workspace' \
      --exclude='.env' \
      --exclude='__pycache__' \
      --exclude='.pytest_cache' \
      --exclude='dist' \
      --exclude='biotop.pid' \
      -cf - . | tar -C "$dst_norm" -xf -
  fi
}

_find_python() {
  local cand resolved
  for cand in python3.12 python3.11 python3.13 python3.10; do
    resolved="$(command -v "$cand" 2>/dev/null || true)"
    if [ -n "$resolved" ] && "$resolved" -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<(3,14) else 1)" >/dev/null 2>&1; then
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  for cand in python3 python; do
    resolved="$(command -v "$cand" 2>/dev/null || true)"
    if [ -n "$resolved" ] && "$resolved" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >/dev/null 2>&1; then
      printf '%s\n' "$resolved"
      return 0
    fi
  done
  return 1
}

_install_shortcuts() {
  local icon_svg="$APP_DIR/assets/icons/biotop.svg"
  local icon_png="$APP_DIR/assets/icons/biotop_512.png"
  local icon_icns="$APP_DIR/assets/icons/biotop.icns"
  [ -f "$icon_png" ] || icon_png="$APP_DIR/assets/icons/biotop.png"

  if [ "$OS_NAME" = "Darwin" ]; then
    local app_bundle="$HOME/Applications/BioTop Studio.app"
    local macos_dir="$app_bundle/Contents/MacOS"
    local res_dir="$app_bundle/Contents/Resources"
    mkdir -p "$macos_dir" "$res_dir"
    if [ -f "$icon_icns" ]; then
      cp "$icon_icns" "$res_dir/biotop.icns"
    elif [ -f "$icon_png" ]; then
      cp "$icon_png" "$res_dir/biotop.png"
    fi

    cat > "$app_bundle/Contents/Info.plist" <<PLIST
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
  <string>$APP_VERSION</string>
  <key>CFBundleVersion</key>
  <string>$APP_VERSION</string>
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
APP_DIR="$APP_DIR"
osascript - "$APP_DIR" <<'OSA'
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
    echo "${C_EMERALD}[BioTopo OK]${C_RESET} $app_bundle"
  else
    local data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
    local apps_dir="$data_home/applications"
    local icon_512_dir="$data_home/icons/hicolor/512x512/apps"
    local icon_svg_dir="$data_home/icons/hicolor/scalable/apps"
    mkdir -p "$apps_dir" "$icon_512_dir" "$icon_svg_dir"

    if [ -f "$icon_png" ]; then
      cp "$icon_png" "$icon_512_dir/biotop-studio.png"
    fi
    if [ -f "$icon_svg" ]; then
      cp "$icon_svg" "$icon_svg_dir/biotop-studio.svg"
    fi

    local desktop_file="$apps_dir/biotop-studio.desktop"
    local icon_val="biotop-studio"
    if [ ! -f "$icon_512_dir/biotop-studio.png" ] && [ -f "$icon_svg" ]; then
      icon_val="$icon_svg"
    fi

    cat > "$desktop_file" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=BioTop Studio
GenericName=Bionic 3D CAD & Topology Optimization
Comment=3D Bionic Design & Topology Optimization
Exec="$APP_DIR/start_mac_linux.sh"
Path=$APP_DIR
Icon=$icon_val
Terminal=true
Categories=Science;Engineering;Graphics;3DGraphics;
StartupNotify=true
Actions=OpenProjects;Update;Uninstall;

[Desktop Action OpenProjects]
Name=Open Projects Folder
Exec=xdg-open "$USER_WORKSPACE_ROOT"

[Desktop Action Update]
Name=Update BioTop Studio
Exec="$APP_DIR/start_mac_linux.sh" --update

[Desktop Action Uninstall]
Name=Uninstall BioTop Studio
Exec="$APP_DIR/uninstall_mac_linux.sh"
DESKTOP
    chmod +x "$desktop_file"

    if command -v update-desktop-database >/dev/null 2>&1; then
      update-desktop-database "$apps_dir" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
      gtk-update-icon-cache -f -t "$data_home/icons/hicolor" >/dev/null 2>&1 || true
    fi

    if [ -d "$HOME/Desktop" ]; then
      local desk_shortcut="$HOME/Desktop/BioTop Studio.desktop"
      cp "$desktop_file" "$desk_shortcut"
      chmod +x "$desk_shortcut"
      if command -v gio >/dev/null 2>&1; then
        gio set "$desk_shortcut" metadata::trusted true >/dev/null 2>&1 || true
      fi
      echo "${C_EMERALD}[BioTopo OK]${C_RESET} $desk_shortcut"
    fi
    echo "${C_EMERALD}[BioTopo OK]${C_RESET} $desktop_file"
  fi
}

_write_manifest() {
  local now_iso
  now_iso="$(date -u '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo 'unknown')"
  cat > "$MANIFEST_PATH" <<JSON
{
  "app_name": "BioTop Studio",
  "version": "$APP_VERSION",
  "installed_at": "$now_iso",
  "install_dir": "$INSTALL_ROOT",
  "app_dir": "$APP_DIR",
  "venv_dir": "$VENV_DIR",
  "workspace_dir": "$USER_WORKSPACE_ROOT",
  "env_file": "$ENV_FILE",
  "github_repo": "$GITHUB_REPO"
}
JSON
}

_run_install() {
  _stop_running_instance
  echo "${C_YELLOW}$(_msg copying_app)${C_RESET}"
  _copy_app_tree

  echo "${C_YELLOW}$(_msg checking_py)${C_RESET}"
  local py_bin=""
  if ! py_bin="$(_find_python)"; then
    if [ "$OS_NAME" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
      brew install python@3.12 || true
      py_bin="$(_find_python || true)"
    fi
  fi
  if [ -z "$py_bin" ]; then
    echo "${C_RED}[BioTopo ERROR] Python 3.10+ (recommended 3.12) was not found.${C_RESET}" >&2
    if [ "$OS_NAME" = "Darwin" ]; then
      echo "Install with Homebrew: brew install python@3.12" >&2
    else
      echo "Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv python3-pip" >&2
    fi
    return 1
  fi

  _write_manifest

  if [ "$SKIP_VENV" -eq 0 ]; then
    echo "${C_YELLOW}$(_msg preparing_venv)${C_RESET}"
    local reinstall_args=()
    if [ "$REINSTALL" -eq 1 ]; then
      reinstall_args+=("--reinstall")
    fi
    BIOTOPO_VENV_DIR="$VENV_DIR" BIOTOPO_WORKSPACE_DIR="$USER_WORKSPACE_ROOT" BIOTOPO_ENV_FILE="$ENV_FILE" \
      "$py_bin" "$APP_DIR/start.py" --no-browser "${reinstall_args[@]+"${reinstall_args[@]}"}" --check-update || true
    # Ensure venv exists and deps match requirements hash without starting uvicorn
    BIOTOPO_VENV_DIR="$VENV_DIR" BIOTOPO_WORKSPACE_DIR="$USER_WORKSPACE_ROOT" BIOTOPO_ENV_FILE="$ENV_FILE" \
      "$py_bin" -c "import importlib.util, pathlib; spec=importlib.util.spec_from_file_location('s', '$APP_DIR/start.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m._ensure_venv('$UI_LANG', reinstall=bool($REINSTALL))"
  fi

  if [ "$NO_SHORTCUT" -eq 0 ]; then
    echo "${C_YELLOW}$(_msg creating_shortcuts)${C_RESET}"
    _install_shortcuts
  fi

  echo ""
  echo "${C_EMERALD}$(_msg done_install)${C_RESET}"
}

_run_uninstall() {
  _stop_running_instance
  echo "${C_YELLOW}$(_msg uninstalling)${C_RESET}"

  if [ "$OS_NAME" = "Darwin" ]; then
    rm -rf "$HOME/Applications/BioTop Studio.app"
  else
    local data_home="${XDG_DATA_HOME:-$HOME/.local/share}"
    rm -f "$data_home/applications/biotop-studio.desktop"
    rm -f "$HOME/Desktop/BioTop Studio.desktop"
    rm -f "$data_home/icons/hicolor/512x512/apps/biotop-studio.png"
    rm -f "$data_home/icons/hicolor/scalable/apps/biotop-studio.svg"
    if command -v update-desktop-database >/dev/null 2>&1; then
      update-desktop-database "$data_home/applications" >/dev/null 2>&1 || true
    fi
  fi

  # Leave source directory cleanly before deleting install root
  cd /tmp 2>/dev/null || cd "$HOME" || true
  if [ -d "$INSTALL_ROOT" ]; then
    rm -rf "$INSTALL_ROOT"
  fi

  if [ "$KEEP_PROJECTS" -eq 0 ] && [ -d "$USER_WORKSPACE_ROOT" ]; then
    rm -rf "$USER_WORKSPACE_ROOT"
    echo "${C_YELLOW}$(_msg removed_projects)${C_RESET}"
  else
    echo "${C_CYAN}$(_msg kept_projects)${C_RESET}"
  fi

  echo "${C_EMERALD}$(_msg done_uninstall)${C_RESET}"
}

# Optional native GUI menu when interactive & not forced to CLI/Yes
_maybe_gui_select() {
  if [ "$CLI_FLAG" -eq 1 ] || [ "$YES_FLAG" -eq 1 ] || [ "$MODE" = "uninstall" ]; then
    return 0
  fi

  if [ "$OS_NAME" != "Darwin" ] && [ -n "${DISPLAY:-${WAYLAND_DISPLAY:-}}" ] && command -v zenity >/dev/null 2>&1; then
    local icon_arg=""
    if [ -f "$SOURCE_DIR/assets/icons/biotop_512.png" ]; then
      icon_arg="--window-icon=$SOURCE_DIR/assets/icons/biotop_512.png"
    fi
    local choice=""
    if [ "$IS_INSTALLED" -eq 1 ]; then
      choice="$(zenity --list --radiolist \
        --title="$(_msg title)" \
        ${icon_arg:+"$icon_arg"} \
        --width=520 --height=290 \
        --text="$(_msg gui_prompt_installed "$INSTALLED_VER")" \
        --column="" --column="ID" --column="$(_msg title)" --hide-column=2 \
        TRUE "update" "$(_msg act_update)" \
        FALSE "repair" "$(_msg act_repair)" \
        FALSE "uninstall" "$(_msg act_uninstall)" 2>/dev/null || echo "__CANCEL__")"
    else
      if zenity --question --title="$(_msg title)" ${icon_arg:+"$icon_arg"} --width=480 --text="$(_msg gui_prompt_new)" 2>/dev/null; then
        choice="install"
      else
        choice="__CANCEL__"
      fi
    fi
    case "$choice" in
      install) MODE="install"; YES_FLAG=1 ;;
      update) MODE="update"; YES_FLAG=1 ;;
      repair) MODE="update"; REINSTALL=1; YES_FLAG=1 ;;
      uninstall) MODE="uninstall" ;;
      __CANCEL__|"") echo "$(_msg aborted)"; exit 0 ;;
    esac
  elif [ "$OS_NAME" = "Darwin" ] && command -v osascript >/dev/null 2>&1 && [ -t 0 ]; then
    if [ "$IS_INSTALLED" -eq 1 ]; then
      local mac_choice
      mac_choice="$(osascript - "$(_msg title)" "$(_msg gui_prompt_installed "$INSTALLED_VER")" "$(_msg act_update)" "$(_msg act_uninstall)" "$(_msg act_cancel)" <<'OSA' 2>/dev/null || echo "Cancel"
on run argv
  set dlgTitle to item 1 of argv
  set dlgText to item 2 of argv
  set btnUpdate to item 3 of argv
  set btnUn to item 4 of argv
  set btnCancel to item 5 of argv
  set res to display dialog dlgText with title dlgTitle buttons {btnCancel, btnUn, btnUpdate} default button btnUpdate cancel button btnCancel
  return button returned of res
end run
OSA
)"
      if [ "$mac_choice" = "$(_msg act_update)" ]; then
        MODE="update"; YES_FLAG=1
      elif [ "$mac_choice" = "$(_msg act_uninstall)" ]; then
        MODE="uninstall"
      else
        echo "$(_msg aborted)"; exit 0
      fi
    fi
  fi
}

_maybe_gui_select
_print_banner

if [ "$MODE" = "uninstall" ]; then
  if [ "$YES_FLAG" -eq 0 ] && [ -t 0 ]; then
    printf '%s [y/N] ' "$(_msg confirm_uninstall)"
    read -r ans || ans=""
    case "${ans:-N}" in
      [YyTt]*) ;;
      *) echo "$(_msg aborted)"; exit 0 ;;
    esac
    if [ -d "$USER_WORKSPACE_ROOT" ]; then
      printf '%s' "$(_msg ask_keep_projects)"
      read -r keep_ans || keep_ans=""
      case "${keep_ans:-Y}" in
        [Nn]*) KEEP_PROJECTS=0 ;;
        *) KEEP_PROJECTS=1 ;;
      esac
    fi
  fi
  _run_uninstall
  exit 0
fi

_run_install

if [ "$NO_LAUNCH" -eq 0 ] && [ "$SKIP_VENV" -eq 0 ]; then
  if [ "$YES_FLAG" -eq 1 ]; then
    exec "$APP_DIR/start_mac_linux.sh" "${PASS_ARGS[@]+"${PASS_ARGS[@]}"}"
  elif [ -t 0 ]; then
    printf '%s' "$(_msg ask_launch)"
    read -r launch_ans || launch_ans=""
    case "${launch_ans:-Y}" in
      [YyTt]*|"")
        exec "$APP_DIR/start_mac_linux.sh" "${PASS_ARGS[@]+"${PASS_ARGS[@]}"}"
        ;;
    esac
  fi
fi
