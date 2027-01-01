"""Rounds of the loop on the disk: the memory holds one body at a time, and a program that stopped in the middle still has them after the next start.

A loop has a folder `_rounds/<job>` in the outputs: `job.json` says what it was about and how it ended, `<n>/` holds round n:
`round.json` (design, numbers), `body.npz` (triangles and the field of the quick calculation) and the files for download.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

BOOT = uuid.uuid4().hex                                              # this run of the program; a loop "running" in another one was cut off
MOST_JOBS = 2                                                        # loops kept on the disk, the newest ones
LONGEST = 4000                                                       # numbers of an array that still belong to a report; longer ones are fields for the screen
_LOCK = threading.RLock()


def plain(o: Any) -> Any:
    """Reports as JSON: numbers of numpy become numbers, large fields are left out."""
    if o is None or isinstance(o, (str, bool, int)):
        return o
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, np.generic):
        return plain(o.item())
    if isinstance(o, np.ndarray):
        return plain(o.tolist()) if o.size <= LONGEST else None
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items() if not (isinstance(v, np.ndarray) and v.size > LONGEST) and k != "view"}
    if isinstance(o, (list, tuple, set)):
        return [plain(v) for v in o]
    if isinstance(o, Path):
        return str(o)
    return plain(o.model_dump(mode="json")) if hasattr(o, "model_dump") else None


def _write(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_name(f".{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())                                        # the program may be killed a moment later
    os.replace(tmp, path)


def _read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", bool)())          # a junction is the link of Windows (Python 3.12)


def folder(root: Path, job: str, n: Optional[int] = None) -> Path:
    """The folder of a loop, or of its round `n`. Neither a name from outside nor a link that somebody put there leads out of `root`."""
    safe = "".join(ch for ch in str(job) if ch.isalnum() or ch in "-_")
    if not safe or safe != str(job):
        raise KeyError(job)
    way = [Path(root), Path(root) / safe] + ([] if n is None else [Path(root) / safe / str(int(n))])
    if any(_is_link(p) for p in way):
        raise KeyError(f"{job}: a link in the place of a folder")
    return way[-1]


def _jobs(root: Path) -> List[Path]:
    dirs = [d for d in Path(root).glob("*") if not _is_link(d) and (d / "job.json").is_file()] if Path(root).is_dir() and not _is_link(Path(root)) else []
    return sorted(dirs, key=lambda d: (_read(d / "job.json") or {}).get("began", 0.0), reverse=True)


def _at_work(home: Path) -> bool:
    got = _read(home / "job.json") or {}
    return got.get("status") == "running" and got.get("boot") == BOOT


def begin(root: Path, job: str, about: Dict[str, Any]) -> None:
    """A loop starts: of those that are over only the newest stay beside it; one still at work, also an older one, keeps its rounds."""
    with _LOCK:
        home = folder(root, job)
        home.mkdir(parents=True, exist_ok=True)
        _write(home / "job.json", {**plain(about), "job_id": job, "boot": BOOT, "began": time.time(), "status": "running", "history": [], "best_iteration": None})
        over = [d for d in _jobs(root) if not _at_work(d)]
        for old in over[max(0, MOST_JOBS - 1):]:                     # the new one is the last of the places
            shutil.rmtree(old, ignore_errors=True)


def update(root: Path, job: str, **now: Any) -> None:
    with _LOCK:
        try:
            path = folder(root, job) / "job.json"
        except KeyError:
            return
        was = _read(path)
        if was is not None:
            _write(path, {**was, **plain(now)})


def about(root: Path, job: str) -> Optional[Dict[str, Any]]:
    """What is known about a loop. One that was at work when its program stopped is `interrupted`."""
    try:
        got = _read(folder(root, job) / "job.json")
    except KeyError:
        return None
    if got is not None and got.get("status") == "running" and got.get("boot") != BOOT:
        got["status"] = "interrupted"
    if got is not None:
        got["history"] = [h for h in got.get("history") or [] if has(root, job, int(h.get("iteration") or 0))] if got["status"] == "interrupted" else got.get("history") or []
    return got


def newest(root: Path) -> Optional[Dict[str, Any]]:
    for d in _jobs(root):
        return about(root, d.name)
    return None


def has(root: Path, job: str, n: int) -> bool:
    d = folder(root, job, n)
    return (d / "round.json").is_file() and (d / "body.npz").is_file()


def has_safe(root: Path, job: str, n: int) -> bool:
    try:
        return has(root, job, n)
    except (KeyError, ValueError):
        return False


FIELDS = {"xphys": np.float32, "vm_stress": np.float32, "principal_dirs": np.float32, "principal_sigmas": np.float32}


def save(root: Path, job: str, n: int, row: Dict[str, Any]) -> Path:
    """One round; `round.json` comes last, so that a round cut off in the middle does not count."""
    with _LOCK:                                                      # cleaning waits until the round is whole
        return _save(root, job, n, row)


def _save(root: Path, job: str, n: int, row: Dict[str, Any]) -> Path:
    d = folder(root, job, n)
    d.mkdir(parents=True, exist_ok=True)
    mesh, fem = row["mesh"], None
    arrays = {"v": np.asarray(mesh.vertices, np.float64), "f": np.asarray(mesh.faces, np.int32)}
    if row.get("fem_tuple"):
        res, dims = row["fem_tuple"]
        fem = {"dims": [int(k) for k in dims], **{k: plain(getattr(res, k, None)) for k in ("compliance_history", "volume_history", "iterations", "max_disp_mm", "disp_per_case", "compliance", "time_s", "solver_stats")}}
        arrays.update({k: np.asarray(getattr(res, k), t) for k, t in FIELDS.items() if getattr(res, k, None) is not None})
    tmp = d / f".{uuid.uuid4().hex[:8]}.tmp.npz"
    np.savez(tmp, **arrays)
    os.replace(tmp, d / "body.npz")
    _write(d / "round.json", {"spec": row["spec"].model_dump(mode="json"), "fem": fem, **{k: plain(row.get(k)) for k in ("solver_meta", "print_report", "bed_fit", "volume", "preview")}})
    return d


def keep_file(root: Path, job: str, n: int, src: Path) -> Path:
    """A copy of one more file of the round (STL, OBJ, colours)."""
    with _LOCK:
        d = folder(root, job, n)
        d.mkdir(parents=True, exist_ok=True)
        to = d / src.name
        if _is_link(to):
            to.unlink()
        return Path(shutil.copy2(src, to))


def load(root: Path, job: str, n: int) -> Optional[Dict[str, Any]]:
    """The round with its body, read anew every time: nothing of it stays in the memory."""
    import trimesh

    from biotopo.engine.fem import FEMResult
    from biotopo.models import BionicSpec

    try:
        d = folder(root, job, n)
    except (KeyError, ValueError):
        return None
    row = _read(d / "round.json")
    if row is None or not (d / "body.npz").is_file():
        return None
    with np.load(d / "body.npz", allow_pickle=False) as z:
        mesh = trimesh.Trimesh(z["v"], z["f"], process=False)
        fem = row.pop("fem", None)
        fields = {k: z[k] for k in FIELDS if k in z.files}
    row["fem_tuple"] = (FEMResult(**{**{k: v for k, v in fem.items() if k != "dims"}, **fields}), tuple(fem["dims"])) if fem and "xphys" in fields and "vm_stress" in fields else None
    row.update(mesh=mesh, spec=BionicSpec.model_validate(row["spec"]))
    return row
