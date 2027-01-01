"""Public VPS Sandbox & Session Isolation helpers (`BIOTOP_PUBLIC_DEMO=1`).

Zero-overhead in local single-user mode. When `BIOTOP_PUBLIC_DEMO=1` is enabled:
- Blocks dangerous host/local endpoints (`/api/server/shutdown`, `POST /api/ai/settings`,
  `/api/open_freecad`, `/api/open_blender`, `/api/antigravity/launch`).
- Creates per-visitor directories under `workspace/sessions/<uuid>/` with TTL cleanup (default 2 h). NOTE: the active model,
  projects and outputs are still SHARED between visitors; do not expose publicly until requests are routed per session.
- Bounds concurrent heavy compute jobs with a Semaphore (default 2) and timeout (default 45 s).
- Reads BYOK (Bring Your Own Key) credentials strictly from per-request headers (`X-BYOK-API-Key`,
  `X-BYOK-Provider`) into a `ContextVar` — never written to `.env` or disk.
- Redacts server filesystem paths from info endpoints (`/api/ai/integration-info`, `/api/ai/settings`).
"""

from __future__ import annotations

import contextvars
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

_TRUE_VALUES = {"1", "true", "yes", "on"}
_SAFE_SESSION_RE = re.compile(r"^[a-f0-9]{16,64}$")

BLOCKED_DEMO_PATHS_ANY_METHOD = frozenset({
    "/api/server/shutdown",
    "/api/open_freecad",
    "/api/open_blender",
    "/api/antigravity/launch",
})

BLOCKED_DEMO_POST_PATHS = frozenset({
    "/api/ai/settings",
    "/api/ai/connect_key",
})

COMPUTE_QUEUE_PATHS = frozenset({
    "/api/atlas/rebuild",
    "/api/atlas/touch",
    "/api/atlas/chat/build",
    "/api/evolve",
    "/api/stage/fem",
    "/api/stage/mesh",
    "/api/stage/print_prep",
    "/api/final_check",
    "/api/body/import",
    "/api/sketch",
    "/api/split/check",
    "/api/project/import_bundle",
    "/api/bench/evaluate",
})
COMPUTE_QUEUE_PREFIXES = ("/api/sketch/",)                              # from_text, beside, {id}/use, {id}/edit: each of them computes a body

SESSION_COOKIE_NAME = "biotop_session"
SESSION_HEADER_NAME = "X-Biotop-Session"

CURRENT_SESSION_ID: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "biotop_demo_session_id", default=None
)
CURRENT_BYOK: contextvars.ContextVar[Dict[str, Optional[str]]] = contextvars.ContextVar(
    "biotop_demo_byok", default={"provider": None, "api_key": None}
)


def is_public_demo_enabled() -> bool:
    for var in ("BIOTOP_PUBLIC_DEMO", "BIOTOPO_PUBLIC_DEMO"):
        if os.getenv(var, "").strip().lower() in _TRUE_VALUES:
            return True
    return False


def demo_session_ttl_sec() -> float:
    try:
        return max(60.0, float(os.getenv("BIOTOP_DEMO_TTL_SEC", "7200")))
    except ValueError:
        return 7200.0


def demo_max_concurrent_compute() -> int:
    try:
        return max(1, min(16, int(os.getenv("BIOTOP_DEMO_MAX_COMPUTE", "2"))))
    except ValueError:
        return 2


def demo_compute_timeout_sec() -> float:
    try:
        return max(5.0, min(300.0, float(os.getenv("BIOTOP_DEMO_TIMEOUT_SEC", "45"))))
    except ValueError:
        return 45.0


def is_blocked_in_demo(path: str, method: str) -> bool:
    norm = str(path or "").rstrip("/") or "/"
    m = str(method or "GET").upper()
    if norm in BLOCKED_DEMO_PATHS_ANY_METHOD:
        return True
    if m in ("POST", "PUT", "PATCH", "DELETE") and norm in BLOCKED_DEMO_POST_PATHS:
        return True
    return False


def uses_compute_queue(path: str, method: str) -> bool:
    """Heavy requests of the demo wait for one of a few places (`demo_max_concurrent_compute`)."""
    norm = str(path or "").rstrip("/") or "/"
    return str(method or "GET").upper() == "POST" and (norm in COMPUTE_QUEUE_PATHS or norm.startswith(COMPUTE_QUEUE_PREFIXES))


def extract_byok_context(headers: Mapping[str, str]) -> Dict[str, Optional[str]]:
    """Extract ephemeral BYOK credentials from request headers (never persisted)."""
    low = {str(k).lower(): str(v).strip() for k, v in headers.items()}
    api_key = low.get("x-byok-api-key") or None
    provider = low.get("x-byok-provider") or None
    return {"provider": provider, "api_key": api_key}


# Absolute host paths also when embedded in a message, e.g. "Brak katalogu mostu (/home/<user>/bridge)".
# URL paths ("/api/...", "http://host/home/x") are left alone: a host path is not preceded by a word char, ':' or '/'.
_HOST_PATH_RE = re.compile(
    r"(?<![\w:/.])(?:/(?:home|root|Users|tmp|var/tmp|opt|mnt|media)/|/app/workspace)[^\s'\"()<>,;]*"
    r"|(?<!\w)[A-Za-z]:\\{1,2}[^\s'\"()<>,;]+"
)


def _looks_like_path_key(key: str) -> bool:
    k = key.lower()
    return any(tok in k for tok in ("_path", "file_path", "repo_root", "workspace_dir", "start_py", "env_file"))


def sanitize_public_payload(obj: Any) -> Any:
    """Redact local filesystem paths from responses when running in public demo mode."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            if _looks_like_path_key(str(k)):
                cleaned[k] = "[redacted]"
            else:
                cleaned[k] = sanitize_public_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_public_payload(x) for x in obj]
    if isinstance(obj, str):
        if obj.startswith(("/home/", "/app/workspace", "/root/", "/tmp/")) and len(obj) > 8:
            return "[redacted]"
        return _HOST_PATH_RE.sub("[redacted]", obj)
    return obj


@dataclass
class DemoSession:
    session_id: str
    root_dir: Path
    created_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)

    @property
    def outputs_dir(self) -> Path:
        return self.root_dir / "outputs"

    @property
    def projects_dir(self) -> Path:
        return self.root_dir / "projects"

    @property
    def references_dir(self) -> Path:
        return self.root_dir / "references"


class DemoSessionRegistry:
    """Thread-safe in-memory + filesystem registry for isolated visitor sandboxes."""

    def __init__(self, base_sessions_dir: Path) -> None:
        self.base_sessions_dir = Path(base_sessions_dir)
        self._lock = threading.Lock()
        self._sessions: Dict[str, DemoSession] = {}

    def get_or_create(self, raw_session_id: Optional[str]) -> DemoSession:
        sid = (raw_session_id or "").strip().lower()
        if not _SAFE_SESSION_RE.match(sid):
            sid = uuid.uuid4().hex
        now = time.time()
        with self._lock:
            existing = self._sessions.get(sid)
            if existing is not None:
                existing.last_seen = now
                return existing
            root = self.base_sessions_dir / sid
            for sub in ("outputs", "projects", "references"):
                (root / sub).mkdir(parents=True, exist_ok=True)
            sess = DemoSession(session_id=sid, root_dir=root, created_at=now, last_seen=now)
            self._sessions[sid] = sess
            return sess

    def cleanup_expired(self, ttl_sec: Optional[float] = None, now: Optional[float] = None) -> int:
        ttl = demo_session_ttl_sec() if ttl_sec is None else float(ttl_sec)
        ts = time.time() if now is None else float(now)
        removed = 0
        with self._lock:
            expired_ids = [sid for sid, s in self._sessions.items() if (ts - s.last_seen) > ttl]
            for sid in expired_ids:
                sess = self._sessions.pop(sid)
                try:
                    if sess.root_dir.exists():
                        shutil.rmtree(sess.root_dir, ignore_errors=True)
                except Exception:
                    pass
                removed += 1
        return removed

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)


_COMPUTE_SEM_LOCK = threading.Lock()
_COMPUTE_SEM: Optional[threading.BoundedSemaphore] = None


def get_compute_semaphore() -> threading.BoundedSemaphore:
    global _COMPUTE_SEM
    with _COMPUTE_SEM_LOCK:
        if _COMPUTE_SEM is None:
            _COMPUTE_SEM = threading.BoundedSemaphore(demo_max_concurrent_compute())
        return _COMPUTE_SEM


def reset_compute_semaphore(limit: Optional[int] = None) -> threading.BoundedSemaphore:
    global _COMPUTE_SEM
    with _COMPUTE_SEM_LOCK:
        _COMPUTE_SEM = threading.BoundedSemaphore(limit if limit is not None else demo_max_concurrent_compute())
        return _COMPUTE_SEM
