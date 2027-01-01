"""D11: Multi-material & FGM (Functionally Graded Material) .3mf exporter.

Produces standard .3mf ZIP packages compatible with Bambu Studio, OrcaSlicer, and PrusaSlicer:
  - Main bionic body mesh (extruder 1)
  - Optional extra parts (e.g. dragonfly membranes or TPU tendons on extruder 2+)
  - Optional FGM modifier meshes derived from .biotop.field.npz (vm / rho) and/or spec.zones
    so even single-nozzle FDM printers automatically grade infill density (100% / 60% / base)
  - Metadata/model_settings.config (slicer object/extruder/modifier assignments)
  - Metadata/biotop_metadata.json (BioTop provenance, scale, material, calibration summary)
  - Optional Metadata/thumbnail.png
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

MODEL_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
  <Default Extension="config" ContentType="text/xml"/>
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="png" ContentType="image/png"/>
</Types>
"""

RELS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
  {thumb_rel}
</Relationships>
"""


def _xml_escape(val: str) -> str:
    return (
        str(val)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _format_mesh_xml(obj_id: int, name: str, mesh: trimesh.Trimesh, obj_type: str = "model", digits: int = 4) -> str:
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    v_lines = [f'          <vertex x="{v[0]:.{digits}f}" y="{v[1]:.{digits}f}" z="{v[2]:.{digits}f}"/>' for v in verts]
    t_lines = [f'          <triangle v1="{f[0]}" v2="{f[1]}" v3="{f[2]}"/>' for f in faces]
    return (
        f'    <object id="{obj_id}" name="{_xml_escape(name)}" type="{obj_type}">\n'
        f'      <mesh>\n'
        f'        <vertices>\n'
        + "\n".join(v_lines)
        + "\n        </vertices>\n"
        f'        <triangles>\n'
        + "\n".join(t_lines)
        + "\n        </triangles>\n"
        f'      </mesh>\n'
        f'    </object>'
    )


def _box_mesh_from_bounds(lo: np.ndarray, hi: np.ndarray) -> Optional[trimesh.Trimesh]:
    ext = np.asarray(hi, dtype=np.float64) - np.asarray(lo, dtype=np.float64)
    if np.any(~np.isfinite(ext)) or np.any(ext <= 0.2):
        return None
    center = 0.5 * (np.asarray(lo, dtype=np.float64) + np.asarray(hi, dtype=np.float64))
    box = trimesh.creation.box(extents=ext)
    box.apply_translation(center)
    return box


def _extract_field_modifier_meshes(
    field_npz_path: Optional[Path],
    part_bounds: np.ndarray,
) -> List[Tuple[str, trimesh.Trimesh, str]]:
    """Derive lightweight FGM box modifier meshes from a .biotop.field.npz archive."""
    if field_npz_path is None or not Path(field_npz_path).is_file():
        return []
    mods: List[Tuple[str, trimesh.Trimesh, str]] = []
    try:
        with np.load(str(field_npz_path), allow_pickle=False) as data:
            keys = set(data.files)
            xs = data["xs"] if "xs" in keys else None
            ys = data["ys"] if "ys" in keys else None
            zs = data["zs"] if "zs" in keys else None
            bounds_arr = data["bounds"] if "bounds" in keys else None

            def _mask_to_box(mask: np.ndarray) -> Optional[trimesh.Trimesh]:
                idx = np.argwhere(mask)
                if len(idx) == 0:
                    return None
                lo_i = idx.min(axis=0)
                hi_i = idx.max(axis=0)
                nx, ny, nz = mask.shape
                if xs is not None and ys is not None and zs is not None and len(xs) == nx and len(ys) == ny and len(zs) == nz:
                    lo = np.array([xs[lo_i[0]], ys[lo_i[1]], zs[lo_i[2]]], dtype=np.float64)
                    hi = np.array([xs[hi_i[0]], ys[hi_i[1]], zs[hi_i[2]]], dtype=np.float64)
                elif bounds_arr is not None and np.asarray(bounds_arr).shape == (3, 2):
                    b = np.asarray(bounds_arr, dtype=np.float64)
                    shape_f = np.maximum(1.0, np.array([nx - 1, ny - 1, nz - 1], dtype=np.float64))
                    lo = b[:, 0] + (lo_i / shape_f) * (b[:, 1] - b[:, 0])
                    hi = b[:, 0] + (hi_i / shape_f) * (b[:, 1] - b[:, 0])
                else:
                    b0, b1 = part_bounds[0], part_bounds[1]
                    shape_f = np.maximum(1.0, np.array([nx - 1, ny - 1, nz - 1], dtype=np.float64))
                    lo = b0 + (lo_i / shape_f) * (b1 - b0)
                    hi = b0 + (hi_i / shape_f) * (b1 - b0)
                return _box_mesh_from_bounds(lo, hi)

            vm_key = next((k for k in ("vm", "vm_highres", "von_mises", "stress") if k in keys), None)
            if vm_key is not None:
                vm = np.asarray(data[vm_key], dtype=np.float32)
                if vm.ndim == 3 and np.any(vm > 0):
                    p85 = float(np.percentile(vm[vm > 0], 85))
                    bm = _mask_to_box(vm >= p85)
                    if bm is not None:
                        mods.append(("FGM_HighStress_100pct", bm, "100%"))

            rho_key = next((k for k in ("rho", "rho_fem", "density") if k in keys), None)
            if rho_key is not None:
                rho = np.asarray(data[rho_key], dtype=np.float32)
                if rho.ndim == 3 and np.any(rho >= 0.55):
                    bm = _mask_to_box(rho >= 0.55)
                    if bm is not None:
                        mods.append(("FGM_WolffCore_60pct", bm, "60%"))
    except Exception:
        return []
    return mods


def _extract_zone_modifier_meshes(spec: Any, limit: int = 8) -> List[Tuple[str, trimesh.Trimesh, str]]:
    """Build 100% infill reinforcement modifier meshes around anchor/load/ground_contact zones."""
    mods: List[Tuple[str, trimesh.Trimesh, str]] = []
    for z in getattr(spec, "zones", []) or []:
        if len(mods) >= limit:
            break
        role = getattr(z, "role", "")
        if role not in ("anchor", "load", "ground_contact"):
            continue
        cx, cy, cz = [float(v) for v in getattr(z, "center", (0.0, 0.0, 0.0))]
        r = max(2.0, float(getattr(z, "radius", 6.0)))
        h = max(2.0, float(getattr(z, "height", 8.0)))
        shape = getattr(z, "shape", "cylinder")
        if shape == "box":
            ry = max(2.0, float(getattr(z, "hole_radius", 0.0) or r))
            m = trimesh.creation.box(extents=(2.0 * r, 2.0 * ry, h))
        else:
            m = trimesh.creation.cylinder(radius=r, height=h, sections=16)
        m.apply_translation((cx, cy, cz))
        zname = str(getattr(z, "name", f"zone_{len(mods)+1}")).replace(" ", "_")
        mods.append((f"FGM_Zone_{zname}_100pct", m, "100%"))
    return mods


def _build_model_settings_xml(
    objects: List[Dict[str, Any]],
) -> str:
    root = ET.Element("config")
    for obj in objects:
        oe = ET.SubElement(root, "object", {"id": str(obj["id"])})
        ET.SubElement(oe, "metadata", {"key": "name", "value": str(obj["name"])})
        if obj.get("is_modifier"):
            ET.SubElement(oe, "metadata", {"key": "modifier", "value": "1"})
            ET.SubElement(oe, "metadata", {"key": "sparse_infill_density", "value": str(obj["infill_density"])})
            ET.SubElement(oe, "metadata", {"key": "wall_loops", "value": "4"})
        else:
            ET.SubElement(oe, "metadata", {"key": "extruder", "value": str(obj.get("extruder", 1))})
        pe = ET.SubElement(oe, "part", {"id": str(obj["id"]), "subtype": "modifier_part" if obj.get("is_modifier") else "normal_part"})
        ET.SubElement(pe, "metadata", {"key": "name", "value": str(obj["name"])})
        if obj.get("is_modifier"):
            ET.SubElement(pe, "metadata", {"key": "sparse_infill_density", "value": str(obj["infill_density"])})
        else:
            ET.SubElement(pe, "metadata", {"key": "extruder", "value": str(obj.get("extruder", 1))})
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def export_bionic_3mf(
    mesh: trimesh.Trimesh,
    spec: Any,
    output_path: Path,
    *,
    field_npz_path: Optional[Path] = None,
    extra_parts: Optional[List[Tuple[str, trimesh.Trimesh, int]]] = None,
    preview_png_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Export mesh + FGM infill modifiers + optional multi-material parts to a slicer-ready .3mf ZIP."""
    if mesh is None or len(getattr(mesh, "vertices", ())) == 0 or len(getattr(mesh, "faces", ())) == 0:
        raise ValueError("Brak geometrii — nie można wyeksportować pustej siatki do .3mf.")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proj_name = str(getattr(spec, "project_name", "BioTop_Part") or "BioTop_Part")

    part_bounds = np.asarray(mesh.bounds, dtype=np.float64)
    field_mods = _extract_field_modifier_meshes(field_npz_path, part_bounds)
    zone_mods = _extract_zone_modifier_meshes(spec, limit=max(0, 8 - len(field_mods)))
    all_mods = (field_mods + zone_mods)[:8]

    objects: List[Dict[str, Any]] = [
        {
            "id": 1,
            "name": proj_name,
            "mesh": mesh,
            "obj_type": "model",
            "extruder": 1,
            "is_modifier": False,
        }
    ]
    next_id = 2

    extra_count = 0
    for pname, pmesh, extruder_idx in (extra_parts or []):
        if pmesh is None or len(getattr(pmesh, "faces", ())) == 0:
            continue
        objects.append(
            {
                "id": next_id,
                "name": str(pname),
                "mesh": pmesh,
                "obj_type": "model",
                "extruder": max(1, int(extruder_idx)),
                "is_modifier": False,
            }
        )
        next_id += 1
        extra_count += 1

    for mname, mmesh, infill_str in all_mods:
        objects.append(
            {
                "id": next_id,
                "name": mname,
                "mesh": mmesh,
                "obj_type": "other",
                "extruder": 1,
                "is_modifier": True,
                "infill_density": infill_str,
            }
        )
        next_id += 1

    obj_xml = "\n".join(_format_mesh_xml(o["id"], o["name"], o["mesh"], o["obj_type"]) for o in objects)
    build_items = "\n".join(f'    <item objectid="{o["id"]}"/>' for o in objects if not o["is_modifier"])
    model_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{MODEL_NS}">\n'
        f'  <metadata name="Title">{_xml_escape(proj_name)}</metadata>\n'
        f'  <metadata name="Application">BioTop Studio v1.3 (FGM .3mf)</metadata>\n'
        f'  <resources>\n'
        f'{obj_xml}\n'
        f'  </resources>\n'
        f'  <build>\n'
        f'{build_items}\n'
        f'  </build>\n'
        f'</model>\n'
    )

    has_thumb = preview_png_path is not None and Path(preview_png_path).is_file()
    thumb_rel = (
        '<Relationship Target="/Metadata/thumbnail.png" Id="rel-2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"/>'
        if has_thumb
        else ""
    )
    rels_xml = RELS_XML.format(thumb_rel=thumb_rel)
    settings_xml = _build_model_settings_xml(objects)

    from biotopo.print3d.reality_bridge import resolve_active_reality_calibration

    rc_cal = resolve_active_reality_calibration(spec)
    biotop_meta = {
        "schema": "biotop.3mf_fgm/v1",
        "project_name": proj_name,
        "material": getattr(spec, "material", "pla"),
        "print_material": getattr(spec, "print_material", "pla"),
        "design_scope": getattr(getattr(spec, "bionic", None), "design_scope", "conceptual"),
        "model_scale": float(getattr(getattr(spec, "loads", None), "model_scale", 1.0) or 1.0),
        "field_npz_used": bool(field_mods),
        "modifiers": [
            {"id": o["id"], "name": o["name"], "sparse_infill_density": o["infill_density"]}
            for o in objects
            if o["is_modifier"]
        ],
        "extra_parts": [
            {"id": o["id"], "name": o["name"], "extruder": o["extruder"]}
            for o in objects
            if not o["is_modifier"] and o["id"] != 1
        ],
        "reality_calibration": rc_cal,
    }

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", settings_xml)
        zf.writestr("Metadata/biotop_metadata.json", json.dumps(biotop_meta, indent=2, ensure_ascii=False))
        if has_thumb:
            zf.write(str(preview_png_path), arcname="Metadata/thumbnail.png")

    return {
        "path": str(out_path),
        "size_bytes": int(out_path.stat().st_size),
        "objects_count": len(objects),
        "modifier_meshes_count": len(all_mods),
        "extra_parts_count": extra_count,
        "fgm_enabled": len(all_mods) > 0,
        "field_npz_used": len(field_mods) > 0,
        "slicers_supported": ["Bambu Studio", "OrcaSlicer", "PrusaSlicer"],
    }
