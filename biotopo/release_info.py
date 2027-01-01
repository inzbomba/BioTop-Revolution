"""Single-source version metadata, lightweight .env loader, and release helpers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import re
import subprocess
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

APP_NAME = "BioTop Studio"
APP_ID = "BioTopStudio"
BUNDLE_ID = "tech.quantumidea.biotopstudio"
DEFAULT_GITHUB_REPO = "inzbomba/BioTop-Revolution"
FALLBACK_VERSION = "1.8.0"

ALLOWED_UI_ENV_KEYS: Tuple[str, ...] = (
    "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    "GROK_BRIDGE_DIR",
    "BIOTOPO_BRIDGE_DIR",
)

_VERSION_RE = re.compile(r'^\s*version\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_VERSION_INFO_CACHE: Dict[str, Dict[str, Any]] = {}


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
        raw_lines = env_path.read_text(encoding="utf-8-sig").splitlines()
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
        data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))      # PowerShell 5.1 writes it with a BOM
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def rescue_projects(app_root: Path, workspace: Path) -> int:
    """Up to 1.5.1 the program on Windows did not read its manifest and kept the projects inside its own folder, which an uninstall deletes.
    Copies them once to the folder of the user; a file that is already there stays. Returns how many files were copied."""
    old, new = app_root / "workspace", workspace / "workspace"
    done = new / ".projects_from_app_folder"
    if not old.is_dir() or done.exists() or new.resolve() == old.resolve():
        return 0
    copied = 0
    for src in old.rglob("*"):
        dst = new / src.relative_to(old)
        if src.is_file() and not src.is_symlink() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
    new.mkdir(parents=True, exist_ok=True)
    done.write_text(str(copied), encoding="utf-8")
    return copied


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
        try:
            rescue_projects(root, Path(os.environ["BIOTOPO_WORKSPACE_DIR"]))
        except OSError:                                              # nothing is lost: the old folder stays and the next start tries again
            pass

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


def get_env_file_path(root_dir: Optional[Path] = None) -> Path:
    """Resolve the active .env path identically to bootstrap_runtime_env()."""
    root = Path(root_dir).resolve() if root_dir is not None else Path(__file__).resolve().parent.parent
    explicit_env = os.getenv("BIOTOPO_ENV_FILE", "").strip()
    if explicit_env:
        return Path(explicit_env).expanduser().resolve()
    manifest_path = find_install_manifest(root)
    if manifest_path is not None:
        return (manifest_path.parent / ".env").resolve()
    return (root / ".env").resolve()


def mask_secret_value(val: str) -> str:
    """Says only that a secret is there: no part of it goes back to the browser, not even its ends."""
    return "••••" if (val or "").strip() else ""


def _format_env_value(val: str) -> str:
    """Format an env value safely for .env file storage."""
    cleaned = val.replace("\r", "").replace("\n", "").strip()
    if any(ch in cleaned for ch in (" ", "#", '"', "'", "\t")):
        escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def save_env_keys(updates: Dict[str, Optional[str]], root_dir: Optional[Path] = None) -> Path:
    """Update whitelisted .env keys in-place and synchronize os.environ immediately."""
    for key in updates:
        if key not in ALLOWED_UI_ENV_KEYS:
            raise ValueError(f"Nieobsługiwany lub niedozwolony klucz konfiguracji: {key}")

    env_path = get_env_file_path(root_dir)
    env_path.parent.mkdir(parents=True, exist_ok=True)
    existed = env_path.is_file()
    existing_lines = env_path.read_text(encoding="utf-8").splitlines() if existed else []

    normalized: Dict[str, str] = {}
    for k, v in updates.items():
        if v is None:
            continue
        normalized[k] = str(v).replace("\r", "").replace("\n", "").strip()

    seen_keys = set()
    new_lines = []
    for line in existing_lines:
        stripped = line.strip()
        candidate = stripped[7:].strip() if stripped.startswith("export ") else stripped
        matched_key = None
        if candidate and not candidate.startswith("#") and "=" in candidate:
            k_part = candidate.split("=", 1)[0].strip()
            if k_part in normalized:
                matched_key = k_part
        if matched_key is not None:
            seen_keys.add(matched_key)
            val = normalized[matched_key]
            if val:
                new_lines.append(f"{matched_key}={_format_env_value(val)}")
            # Empty string removes the key cleanly from .env
            continue
        new_lines.append(line)

    for k, val in normalized.items():
        if k in seen_keys or not val:
            continue
        new_lines.append(f"{k}={_format_env_value(val)}")

    content = "\n".join(new_lines).rstrip() + ("\n" if new_lines else "")
    tmp_path = env_path.with_name(f".{env_path.name}.tmp.{os.getpid()}")
    tmp_path.unlink(missing_ok=True)
    try:                                                             # only the owner reads it, from its first byte, also when it replaces an older file
        with os.fdopen(os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(content)
        tmp_path.replace(env_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    for k, val in normalized.items():
        if val:
            os.environ[k] = val
        else:
            os.environ.pop(k, None)

    return env_path


def _run_git_cmd(root: Path, *args: str) -> str:
    """Run a short read-only git query and return trimmed stdout or empty string."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return ""


def get_runtime_version_info(root_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return app version along with optional git dev metadata (cached per root)."""
    root = Path(root_dir).resolve() if root_dir is not None else Path(__file__).resolve().parent.parent
    cache_key = str(root)
    if cache_key in _VERSION_INFO_CACHE:
        return dict(_VERSION_INFO_CACHE[cache_key])

    version = read_pyproject_version(root)
    git_commit = ""
    git_branch = ""
    git_date = ""
    exact_tag = ""

    if (root / ".git").exists():
        git_commit = _run_git_cmd(root, "rev-parse", "--short", "HEAD")
        git_branch = _run_git_cmd(root, "rev-parse", "--abbrev-ref", "HEAD")
        git_date = _run_git_cmd(root, "log", "-1", "--format=%cs")
        exact_tag = _run_git_cmd(root, "describe", "--tags", "--exact-match", "HEAD")

    is_dev = bool(git_commit) and exact_tag != f"v{version}" and find_install_manifest(root) is None
    display = f"v{version} · {git_commit}" if (is_dev and git_commit) else f"v{version}"
    tooltip = (
        f"BioTop Studio v{version} (dev: {git_branch or 'HEAD'} @ {git_commit}, {git_date or 'local'})"
        if (is_dev and git_commit)
        else f"BioTop Studio v{version}"
    )

    info = {
        "version": version,
        "display": display,
        "tooltip": tooltip,
        "is_dev": is_dev,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "git_date": git_date,
    }
    _VERSION_INFO_CACHE[cache_key] = info
    return dict(info)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if `latest` represents a strictly newer version than `current`."""
    return parse_semver(latest) > parse_semver(current)
