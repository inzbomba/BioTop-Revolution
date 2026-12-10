"""Single-source version metadata, lightweight .env loader, and release helpers."""

from __future__ import annotations

import hashlib
import json
import os
import re
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

APP_NAME = "BioTop Studio"
APP_ID = "BioTopStudio"
BUNDLE_ID = "tech.quantumidea.biotopstudio"
DEFAULT_GITHUB_REPO = "inzbomba/BioTop-Revolution"
FALLBACK_VERSION = "1.0.0"

_VERSION_RE = re.compile(r'^\s*version\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)


def get_github_repo() -> str:
    """Return configured GitHub owner/repo slug."""
    val = os.getenv("BIOTOPO_GITHUB_REPO", "").strip()
    return val or DEFAULT_GITHUB_REPO


def read_pyproject_version(root_dir: Optional[Path] = None) -> str:
    """Read package version from pyproject.toml with importlib.metadata fallback."""
    base = Path(root_dir) if root_dir is not None else Path(__file__).resolve().parent.parent
    pyproject = base / "pyproject.toml"
    if pyproject.is_file():
        try:
            text = pyproject.read_text(encoding="utf-8")
            try:
                import tomllib  # Python 3.11+

                data = tomllib.loads(text)
                ver = str(data.get("project", {}).get("version", "")).strip()
                if ver:
                    return ver
            except ImportError:
                pass
            match = _VERSION_RE.search(text)
            if match:
                return match.group(1).strip()
        except Exception:
            pass
    try:
        return importlib_metadata.version("biotopo")
    except Exception:
        return FALLBACK_VERSION


def load_env_file(env_path: Path) -> Dict[str, str]:
    """Parse a simple .env file and populate os.environ without overwriting existing keys."""
    loaded: Dict[str, str] = {}
    if not env_path.is_file():
        return loaded
    try:
        raw_lines = env_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return loaded

    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].strip()
        if "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        if not key:
            continue
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        loaded[key] = val
        os.environ.setdefault(key, val)
    return loaded


def find_install_manifest(app_root: Path) -> Optional[Path]:
    """Return install_manifest.json path if running inside an installed app/ directory."""
    candidate = app_root.parent / "install_manifest.json"
    return candidate if candidate.is_file() else None


def read_install_manifest(manifest_path: Path) -> Dict[str, Any]:
    """Safely load install_manifest.json."""
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def bootstrap_runtime_env(app_root: Optional[Path] = None) -> Dict[str, Any]:
    """Load .env and apply installed-mode workspace defaults without overwriting explicit env vars."""
    root = Path(app_root).resolve() if app_root is not None else Path(__file__).resolve().parent.parent
    manifest_path = find_install_manifest(root)
    manifest = read_install_manifest(manifest_path) if manifest_path is not None else {}

    explicit_env = os.getenv("BIOTOPO_ENV_FILE", "").strip()
    if explicit_env:
        load_env_file(Path(explicit_env))
    elif manifest_path is not None:
        install_env = manifest_path.parent / ".env"
        os.environ.setdefault("BIOTOPO_ENV_FILE", str(install_env))
        load_env_file(install_env)
    else:
        load_env_file(root / ".env")

    ws_from_manifest = str(manifest.get("workspace_dir", "")).strip()
    if ws_from_manifest:
        os.environ.setdefault("BIOTOPO_WORKSPACE_DIR", ws_from_manifest)

    return manifest


def compute_deps_hash(req_file: Path, python_version: str) -> str:
    """Return deterministic SHA-256 hash of Python major.minor + requirements.txt contents."""
    req_bytes = req_file.read_bytes() if req_file.is_file() else b""
    h = hashlib.sha256()
    h.update(python_version.strip().encode("utf-8"))
    h.update(b"\n")
    h.update(req_bytes)
    return h.hexdigest()


def parse_semver(tag: str) -> Tuple[int, ...]:
    """Parse version/tag string like 'v1.2.3' into an integer tuple for comparison."""
    cleaned = (tag or "").strip().lstrip("vV")
    core = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts = []
    for piece in core.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if `latest` represents a strictly newer version than `current`."""
    return parse_semver(latest) > parse_semver(current)
