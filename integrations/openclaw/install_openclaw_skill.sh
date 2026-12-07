#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_SRC="${SCRIPT_DIR}/biotopo-studio"
SKILL_SLUG="biotopo-studio"
GLOBAL_FLAG=""
FORCE_FLAG=""

for arg in "$@"; do
  case "$arg" in
    --global) GLOBAL_FLAG="--global" ;;
    --force) FORCE_FLAG="--force" ;;
    -h|--help)
      cat <<'EOF'
Użycie: ./integrations/openclaw/install_openclaw_skill.sh [--global] [--force]

Instaluje skill `biotopo-studio` z repozytorium BIOTOP do lokalnego OpenClaw.
Opcje:
  --global   Instaluje w współdzielonym katalogu OpenClaw (~/.openclaw/skills)
  --force    Nadpisuje istniejący skill o nazwie biotopo-studio
EOF
      exit 0
      ;;
  esac
done

if [[ ! -f "${SKILL_SRC}/SKILL.md" ]]; then
  echo "Błąd: nie znaleziono ${SKILL_SRC}/SKILL.md" >&2
  exit 1
fi

if command -v openclaw >/dev/null 2>&1; then
  echo "Wykryto OpenClaw CLI ($(openclaw --version 2>/dev/null || echo 'unknown')). Instalowanie skilla '${SKILL_SLUG}'..."
  if openclaw skills install "${SKILL_SRC}" --as "${SKILL_SLUG}" ${GLOBAL_FLAG} ${FORCE_FLAG}; then
    echo "Gotowe! Sprawdź status poleceniem: openclaw skills info ${SKILL_SLUG}"
    exit 0
  fi
  echo "Uwaga: 'openclaw skills install' nie powiodło się — używam bezpośredniego dowiązania do ~/.openclaw/skills/${SKILL_SLUG}." >&2
fi

TARGET_DIR="${HOME}/.openclaw/skills/${SKILL_SLUG}"
mkdir -p "${HOME}/.openclaw/skills"
if [[ -e "${TARGET_DIR}" || -L "${TARGET_DIR}" ]]; then
  if [[ -n "${FORCE_FLAG}" ]]; then
    rm -rf "${TARGET_DIR}"
  else
    echo "Katalog docelowy ${TARGET_DIR} już istnieje. Użyj --force, aby nadpisać." >&2
    exit 1
  fi
fi

ln -s "${SKILL_SRC}" "${TARGET_DIR}"
echo "Utworzono dowiązanie: ${TARGET_DIR} -> ${SKILL_SRC}"
echo "Jeśli OpenClaw Gateway już działa, zrestartuj go: openclaw gateway restart"
