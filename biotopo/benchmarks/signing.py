"""BioTop-Bench: podpisy HMAC-SHA256 i metadane pochodzenia (provenance) wyników."""

from __future__ import annotations

import functools
import hashlib
import hmac
import importlib.metadata
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from biotopo.benchmarks.tasks_catalog import TASKS

SIGNATURE_SCHEMA = "biotop-bench-hmac/1"
_SECRET_ENV = "BIOTOP_BENCH_HMAC_SECRET"
_ENGINE_VERSION_ENV = "BIOTOP_BENCH_ENGINE_VERSION"
_RESERVED_PROVENANCE_KEY = "_provenance"
_VERIFICATION_KEY = "verification"


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


@functools.lru_cache(maxsize=1)
def catalog_sha256() -> str:
    """Deterministyczny skrót SHA-256 kanonicznego JSON-a wszystkich zadań z TASKS."""
    payload = _canonical_json([t.to_dict() for t in TASKS])
    return hashlib.sha256(payload).hexdigest()


def _read_pyproject_version(pyproject_path: Path) -> str:
    if pyproject_path.is_file():
        text = pyproject_path.read_text(encoding="utf-8")
        try:
            import tomllib  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            in_project = False
            for raw_line in text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    in_project = line == "[project]"
                    continue
                if in_project:
                    m = re.match(r'^version\s*=\s*["\']([^"\']+)["\']', line)
                    if m:
                        return m.group(1).strip()
        else:
            data = tomllib.loads(text)
            version = data.get("project", {}).get("version", "")
            if isinstance(version, str) and version.strip():
                return version.strip()
    try:
        return importlib.metadata.version("biotopo")
    except importlib.metadata.PackageNotFoundError:
        return "0.0.0"


@functools.lru_cache(maxsize=1)
def _default_engine_version() -> str:
    repo_root = Path(__file__).resolve().parents[2]
    version = _read_pyproject_version(repo_root / "pyproject.toml")
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return version
    sha = proc.stdout.strip() if proc.returncode == 0 else ""
    return f"{version}+{sha}" if sha else version


def engine_version() -> str:
    """Zwraca wersję silnika (env BIOTOP_BENCH_ENGINE_VERSION lub `<pyproject>+<git_short_sha>`)."""
    override = os.getenv(_ENGINE_VERSION_ENV, "").strip()
    if override:
        return override
    return _default_engine_version()


def _resolve_secret(secret: Optional[str]) -> str:
    raw = os.getenv(_SECRET_ENV, "") if secret is None else secret
    if not isinstance(raw, str):
        raise ValueError("sekret HMAC musi być niepustym tekstem")
    resolved = raw.strip()
    if not resolved:
        raise ValueError(f"brak sekretu HMAC (przekaż secret albo ustaw {_SECRET_ENV})")
    return resolved


def _require_non_empty_str(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"nieprawidłowa wartość pola {label!r}: oczekiwano niepustego tekstu bez skrajnych spacji")
    return value


def canonical_score_payload(
    record: Mapping[str, Any],
    *,
    engine_ver: str,
    catalog_hash: str,
) -> bytes:
    """Kanoniczny ładunek bajtowy wyniku z metadanymi pochodzenia (bez pola `verification`)."""
    if not isinstance(record, Mapping):
        raise ValueError(f"rekord wyniku musi być mapowaniem, otrzymano {type(record).__name__}")
    if _RESERVED_PROVENANCE_KEY in record:
        raise ValueError(f"rekord wyniku nie może zawierać zastrzeżonego klucza {_RESERVED_PROVENANCE_KEY!r}")
    ev = _require_non_empty_str(engine_ver, "engine_version")
    ch = _require_non_empty_str(catalog_hash, "catalog_sha256")
    payload: Dict[str, Any] = {k: v for k, v in record.items() if k != _VERIFICATION_KEY}
    payload[_RESERVED_PROVENANCE_KEY] = {
        "schema": SIGNATURE_SCHEMA,
        "engine_version": ev,
        "catalog_sha256": ch,
    }
    return _canonical_json(payload)


def sign_score_record(
    record: Mapping[str, Any],
    *,
    secret: Optional[str] = None,
    engine_ver: Optional[str] = None,
    catalog_hash: Optional[str] = None,
    signed_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Podpisuje słownik wyniku algorytmem HMAC-SHA256 i dołącza blok `verification`."""
    if not isinstance(record, Mapping):
        raise ValueError(f"rekord wyniku musi być mapowaniem, otrzymano {type(record).__name__}")
    sec = _resolve_secret(secret)
    ev = engine_version() if engine_ver is None else _require_non_empty_str(engine_ver, "engine_version")
    ch = catalog_sha256() if catalog_hash is None else _require_non_empty_str(catalog_hash, "catalog_sha256")
    if signed_at is None:
        ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    else:
        ts = _require_non_empty_str(signed_at, "signed_at")
    payload = canonical_score_payload(record, engine_ver=ev, catalog_hash=ch)
    mac = hmac.new(sec.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return {
        **record,
        _VERIFICATION_KEY: {
            "schema": SIGNATURE_SCHEMA,
            "engine_version": ev,
            "catalog_sha256": ch,
            "signed_at": ts,
            "hmac_sha256": mac,
        },
    }


def verify_score_record(
    record: Mapping[str, Any],
    *,
    secret: Optional[str] = None,
    expected_engine_version: Optional[str] = None,
    expected_catalog_sha256: Optional[str] = None,
    verify_current_catalog: bool = True,
) -> Dict[str, Any]:
    """Weryfikuje podpis HMAC-SHA256 i metadane pochodzenia; zwraca kopię `verification`."""
    if not isinstance(record, Mapping):
        raise ValueError(f"rekord wyniku musi być mapowaniem, otrzymano {type(record).__name__}")
    sec = _resolve_secret(secret)
    ver = record.get(_VERIFICATION_KEY)
    if not isinstance(ver, Mapping):
        raise ValueError("brak lub nieprawidłowy blok 'verification' (wynik niepodpisany)")
    schema = ver.get("schema")
    if schema != SIGNATURE_SCHEMA:
        raise ValueError(f"nieobsługiwany schemat podpisu {schema!r} (oczekiwano {SIGNATURE_SCHEMA!r})")
    ev = _require_non_empty_str(ver.get("engine_version"), "verification.engine_version")
    ch = _require_non_empty_str(ver.get("catalog_sha256"), "verification.catalog_sha256")
    mac = _require_non_empty_str(ver.get("hmac_sha256"), "verification.hmac_sha256")

    if expected_engine_version is not None:
        exp_ev = _require_non_empty_str(expected_engine_version, "expected_engine_version")
        if ev != exp_ev:
            raise ValueError(f"niezgodna wersja silnika: {ev!r} != {exp_ev!r}")

    if expected_catalog_sha256 is not None:
        exp_ch = _require_non_empty_str(expected_catalog_sha256, "expected_catalog_sha256")
        if ch != exp_ch:
            raise ValueError(f"niezgodny skrót katalogu zadań: {ch!r} != {exp_ch!r}")
    elif verify_current_catalog:
        current_ch = catalog_sha256()
        if ch != current_ch:
            raise ValueError(f"niezgodny skrót katalogu zadań: {ch!r} != {current_ch!r}")

    payload = canonical_score_payload(record, engine_ver=ev, catalog_hash=ch)
    expected_mac = hmac.new(sec.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    if not mac.isascii() or not hmac.compare_digest(expected_mac.encode("utf-8"), mac.encode("utf-8")):
        raise ValueError("nieprawidłowy podpis HMAC-SHA256 (dane zostały zmienione lub zły sekret)")
    return dict(ver)
