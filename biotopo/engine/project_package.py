"""A project package (.biotop.zip) that can be opened on another computer, also when the project shows a body from a file.

The package holds `<name>.biotop.json` and, for an imported body, `bodies/<fingerprint>.npz`: the geometry the program works on.
The package is untrusted: only members with names known in advance are read, never written under their own names; sizes are checked before
anything is unpacked; the fingerprint has to agree; and what is said about the body is found out again here, not taken from the package.
"""

from __future__ import annotations

import io
import json
import zipfile
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

import numpy as np
import trimesh

from biotopo.engine.external_body import MAX_EXTENT_MM, MAX_FACES, BodyError, body_id, facts_about, open_body
from biotopo.models import BionicSpec, ExternalBody

MAX_PACKAGE_BYTES = 1024 * 1024 * 1024
MAX_PROJECT_BYTES = 20 * 1024 * 1024
MAX_BODY_BYTES = 24 * (4 * MAX_FACES) + 4096      # unpacked: vertices (at most three per triangle) and triangles, 24 bytes each


def _broken(why_pl: str, why_en: str) -> BodyError:
    return BodyError(f"Nie da się otworzyć tej paczki: {why_pl}. Obecny projekt został bez zmian.", f"This package cannot be opened: {why_en}. The present project has not changed.")


def body_ids(ext: Optional[ExternalBody]) -> List[str]:
    return [] if ext is None else list(dict.fromkeys(q for q in (ext.body_id, ext.parts_id) if q))


def add_bodies(zf: zipfile.ZipFile, ext: Optional[ExternalBody], folder: Path) -> List[str]:
    """Put the stored geometry of the project into the package; returns fingerprints that are not stored any more."""
    gone = []
    for ident in body_ids(ext):
        try:
            open_body(ident, folder)                                     # nothing damaged goes out
        except BodyError:
            gone.append(ident)
            continue
        zf.write(folder / f"{ident}.npz", arcname=f"bodies/{ident}.npz", compress_type=zipfile.ZIP_STORED)
    return gone


def _member(zf: zipfile.ZipFile, name: str, limit: int) -> bytes:
    found = [i for i in zf.infolist() if i.filename == name]
    if len(found) != 1:
        raise _broken(f"pliku {name} nie ma w niej albo jest kilka razy", f"the file {name} is missing or appears more than once")
    if found[0].file_size > limit:
        raise _broken(f"plik {name} jest za duży", f"the file {name} is too large")
    with zf.open(found[0]) as fh:
        data = fh.read(limit + 1)
    if len(data) != found[0].file_size:
        raise _broken(f"plik {name} jest uszkodzony", f"the file {name} is damaged")
    return data


def _array(zf: zipfile.ZipFile, name: str, kind: str, rows: int) -> np.ndarray:
    """An (n, 3) array whose header, size and limits are checked before any memory is taken."""
    raw = _member(zf, name, 24 * rows + 4096)
    fh = io.BytesIO(raw)
    version = np.lib.format.read_magic(fh)
    shape, fortran, dtype = (np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0)(fh)
    if fortran or dtype != np.dtype(kind) or len(shape) != 2 or shape[1] != 3 or not 0 < shape[0] <= rows or len(raw) - fh.tell() != 24 * shape[0]:
        raise _broken("zapis bryły jest niepoprawny", "the record of the body is not valid")
    return np.frombuffer(raw, dtype=dtype, offset=fh.tell()).reshape(shape)


def _body(data: bytes, ident: str) -> trimesh.Trimesh:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if sorted(zf.namelist()) != ["faces.npy", "vertices.npy"]:
            raise _broken("zapis bryły jest niepoprawny", "the record of the body is not valid")
        faces, vertices = _array(zf, "faces.npy", "<i8", MAX_FACES), _array(zf, "vertices.npy", "<f8", 3 * MAX_FACES)
    if faces.min() < 0 or faces.max() >= len(vertices) or not np.isfinite(vertices).all() or float(np.ptp(vertices, axis=0).max()) > MAX_EXTENT_MM:
        raise _broken("zapis bryły jest niepoprawny", "the record of the body is not valid")
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    if body_id(mesh) != ident:
        raise _broken("bryła w środku nie jest tą, którą podaje projekt (inny odcisk)", "the body inside is not the one named by the project (its fingerprint differs)")
    return mesh


def read_package(source: BinaryIO, folder: Path) -> Tuple[BionicSpec, int, Dict[str, trimesh.Trimesh]]:
    """(project, stage it was in, bodies by fingerprint). Writes nothing. A body missing from the package may already be stored in `folder`."""
    try:
        with zipfile.ZipFile(source) as zf:
            names = [i.filename for i in zf.infolist()]
            if len(names) > 1000:
                raise _broken("ma za dużo plików", "it has too many files")
            projects = [n for n in names if n.endswith(".biotop.json") and "/" not in n and "\\" not in n]
            if len(projects) != 1:
                raise _broken("nie ma w niej jednego pliku projektu .biotop.json", "there is no single project file .biotop.json in it")
            raw = json.loads(_member(zf, projects[0], MAX_PROJECT_BYTES).decode("utf-8"))
            spec = BionicSpec.model_validate(raw["spec"] if isinstance(raw, dict) and isinstance(raw.get("spec"), dict) else raw)
            stage = 4
            if names.count("summary.json") == 1:
                summary = json.loads(_member(zf, "summary.json", MAX_PROJECT_BYTES).decode("utf-8"))
                stage = summary.get("active_stage") if isinstance(summary, dict) else 4
            bodies: Dict[str, trimesh.Trimesh] = {}
            for ident in body_ids(spec.external_body):
                if f"bodies/{ident}.npz" in names:
                    bodies[ident] = _body(_member(zf, f"bodies/{ident}.npz", MAX_BODY_BYTES), ident)
                else:
                    try:
                        open_body(ident, folder)
                    except BodyError as exc:
                        raise _broken("nie ma w niej bryły z pliku. Zapisz paczkę jeszcze raz w BioTop 1.6 albo nowszym", "the body from a file is not in it. Save the package again in BioTop 1.6 or newer") from exc
    except BodyError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError, ValueError, KeyError, TypeError, RecursionError) as exc:      # a wrong project is a ValueError too
        raise _broken("plik jest uszkodzony albo nie jest paczką projektu", "the file is damaged or is not a project package") from exc
    return spec, max(1, min(4, stage)) if isinstance(stage, int) else 4, bodies


def record_of(mesh: trimesh.Trimesh, ext: ExternalBody) -> Dict[str, Any]:
    """The same record an import leaves behind, found out again from the geometry."""
    info = facts_about(mesh, ext.units)
    if any(p.get("code") in ("size_differs", "units_differ") for p in ext.problems):
        info["problems"].append({"code": "units_differ", "pl": "Na poprzednim komputerze jednostki albo rozmiar tej bryły nie zgadzały się z zapowiedzią. Wczytaj ją z pliku jeszcze raz.",
                                 "en": "On the previous computer the units or the size of this body did not agree with what was announced. Import it from the file again."})
    came = [{"op": "from_package", "repair": False, "pl": "Bryła przyszła w paczce projektu, już w milimetrach. Jej odcisk się zgadza.", "en": "The body came in a project package, already in millimetres. Its fingerprint agrees."}]
    return {"units": ext.units, "scale": ext.scale, "up_axis": ext.up_axis, "faces": info["faces"], "pieces": info["pieces"], "volume_mm3": info["volume_mm3"], "operations": came, "problems": info["problems"], "notices": info["notices"]}
