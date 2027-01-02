"""Everything a person needs to print and put together a divided model: plates as 3MF and a guide in Polish and English."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import manifold3d as mf
import numpy as np
import trimesh

from biotopo.print3d.assembly_guide import guide_html, make_pictures
from biotopo.print3d.export_3mf import CONTENT_TYPES_XML, MODEL_NS, RELS_XML, _format_mesh_xml, _xml_escape

GUIDES = {"pl": "INSTRUKCJA_PL.html", "en": "ASSEMBLY_GUIDE_EN.html"}


def plate_3mf(plate: Dict[str, Any], parts: Dict[int, Any], labels: Dict[int, str], title: str) -> bytes:
    """One plate: every part is an object of its own, already turned and in its place on the bed."""
    objects = []
    for k, p in enumerate(plate["parts"], start=1):
        m = parts[p["part_id"]].to_mesh()
        a = np.asarray(p["matrix"], dtype=np.float64)
        v = np.asarray(m.vert_properties, dtype=np.float64)[:, :3] @ a[:, :3].T + a[:, 3]
        t = np.asarray(m.tri_verts, dtype=np.int64)
        if p.get("_stand") is not None:                                    # the part and its stand are one object: they are printed together
            both = (parts[p["part_id"]].transform(a.tolist()) + p["_stand"]).to_mesh()
            v, t = np.asarray(both.vert_properties, dtype=np.float64)[:, :3], np.asarray(both.tri_verts, dtype=np.int64)
        v[:, 2] -= v[:, 2].min()                                           # exactly on the bed, whatever the rounding
        objects.append(_format_mesh_xml(k, labels[p["part_id"]], trimesh.Trimesh(v, t, process=False), digits=6))      # with four digits two corners of a fine seam once fell together and the part was no longer closed
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="{MODEL_NS}">\n  <metadata name="Title">{_xml_escape(title)}</metadata>\n  <resources>\n' + "\n".join(objects)
             + "\n  </resources>\n  <build>\n" + "\n".join(f'    <item objectid="{k}"/>' for k in range(1, len(objects) + 1)) + "\n  </build>\n</model>\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", RELS_XML.format(thumb_rel=""))
        zf.writestr("3D/3dmodel.model", model)
    return buf.getvalue()


def extra_files(parts: Sequence[mf.Manifold], rows: Sequence[Dict[str, Any]], project: str, layout: Dict[str, Any], plan: Dict[str, Any], seams: Sequence[Dict[str, Any]],
                notices: Sequence[Dict[str, str]], clearance_mm: Any, stl_flat: bool = False, printed: Optional[Sequence[Any]] = None, middle: Optional[Dict[str, Any]] = None, section: str = "") -> Dict[str, bytes]:
    """{name in the package: content}: plates/plate_01.3mf, ... and one guide per language. `printed`: the parts for the plates when they differ inside from the ones in the pictures."""
    solids = {int(r["index"]): m for r, m in zip(rows, printed or parts)}
    labels = part_labels(rows)
    out = {f"plates/plate_{q['plate']:02d}.3mf": plate_3mf(q, solids, labels, f"{project}, plate {q['plate']}") for q in layout["plates"]}
    pictures = make_pictures(parts, rows, plan, labels)
    for lang, name in GUIDES.items():
        out[name] = guide_html(lang, project, rows, layout, plan, seams, notices, clearance_mm, pictures, labels, stl_flat, middle, section).encode("utf-8")
    return out


def part_labels(rows: Sequence[Dict[str, Any]]) -> Dict[int, str]:
    """The number, or the name when the part came from outside under a name of its own (`own_name`)."""
    return {int(r["index"]): str(r["name"]) if r.get("own_name") and str(r.get("name") or "").strip() else str(r["index"]) for r in rows}


def publish(pairs: Sequence[Tuple[Path, Path]]) -> None:
    """Finished packages take the place of the old ones."""
    for tmp, path in pairs:
        tmp.replace(path)


def write_package(zip_paths: Sequence[Path], files: Sequence[Path], extras: Dict[str, bytes], manifest: Optional[Dict[str, Any]], manifest_name: str) -> List[Tuple[Path, Path]]:
    """Write the package next to its places; `publish` puts it there when everything else is ready."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(extras, key=lambda q: (q.startswith("plates/"), q)):
            zf.writestr(name, extras[name], compress_type=zipfile.ZIP_STORED if name.endswith(".3mf") else zipfile.ZIP_DEFLATED)
        for fp in files:
            zf.write(fp, arcname=fp.name)
        if manifest is not None:
            zf.writestr(manifest_name, json.dumps(manifest, indent=2, ensure_ascii=False))
    pairs = [(path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"), path) for path in zip_paths]
    for tmp, _path in pairs:
        tmp.write_bytes(buf.getvalue())
    return pairs
