"""Precision B-Rep CAD Interfaces & Manifold Surface Polishing using manifold3d."""

from __future__ import annotations
import math
from typing import Any, Dict, List, Optional, Tuple
import manifold3d as mf
import numpy as np
import trimesh

from biotopo.models import POLYGON_AXES, BionicSpec, FunctionalZone, get_ground_contact_zones, get_ground_plane_z


def _clean_trimesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Clean duplicate/degenerate faces and normalize winding before Manifold conversion."""
    m = mesh.copy()
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()
    m.fix_normals()
    return m


def trimesh_to_manifold(mesh: trimesh.Trimesh) -> Optional[mf.Manifold]:
    """Convert a watertight Trimesh into a validated manifold3d.Manifold with repair fallbacks."""
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return None

    def _build(tm: trimesh.Trimesh) -> Optional[mf.Manifold]:
        try:
            mf_mesh = mf.Mesh(
                vert_properties=np.asarray(tm.vertices, dtype=np.float32),
                tri_verts=np.asarray(tm.faces, dtype=np.uint32),
            )
            man = mf.Manifold(mf_mesh)
            if man.status() == mf.Error.NoError and not man.is_empty():
                return man
        except Exception:
            return None
        return None

    # Fast path: already-valid meshes (e.g. output of manifold_to_trimesh) must NOT have vertices collapsed!
    man = _build(mesh)
    if man is not None:
        return man

    cleaned = _clean_trimesh(mesh)
    man = _build(cleaned)
    if man is not None:
        return man

    # Fallback 1: repair holes/winding on full mesh
    try:
        repaired = cleaned.copy()
        trimesh.repair.fill_holes(repaired)
        trimesh.repair.fix_winding(repaired)
        trimesh.repair.fix_inversion(repaired)
        man = _build(_clean_trimesh(repaired))
        if man is not None:
            return man
    except Exception:
        pass

    # Fallback 2: repair components individually; only drop tiny slivers (<25% faces), never the main body
    try:
        all_comps = sorted(cleaned.split(only_watertight=False), key=lambda c: len(c.faces), reverse=True)
        if all_comps:
            total_faces = len(cleaned.faces)
            largest_faces = len(all_comps[0].faces)
            valid_mans: List[mf.Manifold] = []
            kept_faces = 0
            largest_ok = False
            for idx_c, comp in enumerate(all_comps):
                if len(comp.faces) < 12:
                    continue
                m_c = _build(_clean_trimesh(comp))
                if m_c is None:
                    try:
                        rep_c = comp.copy()
                        trimesh.repair.fill_holes(rep_c)
                        trimesh.repair.fix_winding(rep_c)
                        trimesh.repair.fix_inversion(rep_c)
                        m_c = _build(_clean_trimesh(rep_c))
                    except Exception:
                        m_c = None
                if m_c is not None:
                    valid_mans.append(m_c)
                    kept_faces += len(comp.faces)
                    if idx_c == 0:
                        largest_ok = True
            if valid_mans and (largest_ok or kept_faces >= 0.75 * total_faces):
                return mf.Manifold.batch_boolean(valid_mans, mf.OpType.Add) if len(valid_mans) > 1 else valid_mans[0]
    except Exception:
        pass

    return None


def manifold_to_trimesh(man: mf.Manifold) -> trimesh.Trimesh:
    """Convert a manifold3d.Manifold back to a Trimesh preserving exact manifold vertex topology."""
    out = man.to_mesh()
    verts = np.asarray(out.vert_properties[:, :3], dtype=np.float64)
    faces = np.asarray(out.tri_verts, dtype=np.int64)
    # process=False preserves exact 2-manifold vertex sharing without collapsing sub-tolerance micro-edges
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def _orient_manifold(man: mf.Manifold, axis: str) -> mf.Manifold:
    """Orient a Z-aligned primitive along 'x', 'y', or 'z'."""
    if axis == "x":
        return man.rotate([0.0, 90.0, 0.0])
    if axis == "y":
        return man.rotate([90.0, 0.0, 0.0])
    return man


def _arched_portal_manifold(radius: float, depth: float, axis: str) -> mf.Manifold:
    """Build a crisp arched doorway/window prism (semicircle crown + straight jambs)."""
    r = max(1.0, float(radius))
    n_arc = 32
    pts: List[List[float]] = [[-r, -r], [r, -r]]
    for ang in np.linspace(0.0, np.pi, n_arc):
        pts.append([float(r * np.cos(ang)), float(r * np.sin(ang))])

    cs = mf.CrossSection([pts])
    prism = mf.Manifold.extrude(cs, depth).translate([0.0, 0.0, -depth * 0.5])
    if axis == "y":
        return prism.rotate([90.0, 0.0, 0.0])
    if axis == "x":
        return prism.rotate([90.0, 0.0, 90.0])
    return mf.Manifold.cylinder(depth, r, r, 64, center=True)


def _rounded_box_manifold(rx: float, ry: float, h: float, rnd: float) -> mf.Manifold:
    """Build a Z-extruded box with rounded XY corners of radius `rnd`."""
    r_c = float(np.clip(rnd, 0.0, min(rx, ry) * 0.85))
    if r_c <= 0.2:
        return mf.Manifold.cube([rx * 2.0, ry * 2.0, h], center=True)
    ix = max(0.25, rx - r_c)
    iy = max(0.25, ry - r_c)
    pts: List[List[float]] = []
    corners = [
        (ix, iy, 0.0, 0.5 * np.pi),
        (-ix, iy, 0.5 * np.pi, np.pi),
        (-ix, -iy, np.pi, 1.5 * np.pi),
        (ix, -iy, 1.5 * np.pi, 2.0 * np.pi),
    ]
    for cx_c, cy_c, a0, a1 in corners:
        for ang in np.linspace(a0, a1, 8, endpoint=False):
            pts.append([float(cx_c + r_c * np.cos(ang)), float(cy_c + r_c * np.sin(ang))])
    cs = mf.CrossSection([pts])
    return mf.Manifold.extrude(cs, h).translate([0.0, 0.0, -h * 0.5])


def zone_to_manifold(
    zone: FunctionalZone,
    use_hole: bool = False,
    height_pad: float = 0.0,
    radius_override: Optional[float] = None,
    portal_arch: bool = False,
) -> Optional[mf.Manifold]:
    """Create an exact 64-segment CAD Manifold solid representing a FunctionalZone."""
    r = float(radius_override if radius_override is not None else (zone.hole_radius if (use_hole and zone.hole_radius > 0.05) else zone.radius))
    if r <= 0.1:
        return None
    h = max(1.0, float(zone.height) + float(height_pad))

    if zone.shape == "polygon" and getattr(zone, "polygon_xy", None) and len(zone.polygon_xy) >= 3:
        poly_pts = [[float(p[0]), float(p[1])] for p in zone.polygon_xy]
        cs = mf.CrossSection([poly_pts])
        if cs.is_empty():
            return None
        order = POLYGON_AXES[zone.axis]
        prism = mf.Manifold.extrude(cs, h).translate([0.0, 0.0, float(zone.center[order[2]]) - 0.5 * h])
        if zone.axis == "z":
            return prism
        turn = np.zeros((3, 4))
        for local, world in enumerate(order):
            turn[world, local] = 1.0
        return prism.transform(turn)

    if portal_arch and zone.shape == "cylinder" and zone.axis in ("x", "y"):
        solid = _arched_portal_manifold(r, h, zone.axis)
    elif zone.shape == "sphere":
        solid = mf.Manifold.sphere(r, 48)
    elif zone.shape == "ellipsoid":
        ry = float(zone.hole_radius) if (not use_hole and zone.hole_radius > 0.2) else r
        solid = mf.Manifold.sphere(1.0, 48).scale([r, ry, h * 0.5])
    elif zone.shape == "dome":
        ry = float(zone.hole_radius) if (not use_hole and zone.hole_radius > 0.2) else r
        dome = mf.Manifold.sphere(1.0, 48).trim_by_plane([0.0, 0.0, 1.0], 0.0)
        solid = dome.scale([r, ry, h]).translate([0.0, 0.0, -h * 0.5])
    elif zone.shape == "box":
        ry = float(zone.hole_radius) if (not use_hole and zone.hole_radius > 0.2) else r
        rnd = float(getattr(zone, "rounded_mm", 0.0) or 0.0)
        solid = _rounded_box_manifold(r, ry, h, rnd) if rnd > 0.2 else mf.Manifold.cube([r * 2.0, ry * 2.0, h], center=True)
    else:
        cyl = mf.Manifold.cylinder(h, r, r, 64, center=True)
        solid = _orient_manifold(cyl, zone.axis)

    return solid.translate(list(zone.center))


def _through(body: mf.Manifold, zone: FunctionalZone, cutter: mf.Manifold, reach: float) -> mf.Manifold:
    """Hole of a screw, longer by the skin that a coarse grid leaves beyond its ends (up to `reach`).

    The body spills a fraction of a grid cell over the wall or floor, so a hole of the declared length would stay blind.
    Where the material goes on beyond `reach` the hole is blind on purpose and keeps its length.
    """
    axis = {"x": 0, "y": 1, "z": 2}[zone.axis]
    box = cutter.bounding_box()
    parts = [cutter]
    for side, end in ((-1.0, box[axis]), (1.0, box[3 + axis])):
        centre = list(zone.center)
        centre[axis] = end + side * 0.5 * reach
        probe = zone_to_manifold(zone.model_copy(update={"center": tuple(centre), "height": reach}), use_hole=True)
        inside = probe ^ body if probe is not None else None
        if inside is None or inside.is_empty():
            continue
        skins = [q.bounding_box() for q in inside.decompose()]
        skins = [q for q in skins if side * ((q[axis] if side > 0 else q[3 + axis]) - end) < 0.02]                 # right at the end of the hole, not another wall behind a gap
        if not skins:
            continue
        deep = max(side * ((q[3 + axis] if side > 0 else q[axis]) - end) for q in skins)
        if deep < reach - 1e-3:
            centre[axis] = end + side * 0.5 * (deep + 0.2 - 0.02)
            more = zone_to_manifold(zone.model_copy(update={"center": tuple(centre), "height": deep + 0.22}), use_hole=True)
            if more is not None:
                parts.append(more)
    return parts[0] if len(parts) == 1 else mf.Manifold.batch_boolean(parts, mf.OpType.Add)


def _keep_out_cutter(body: mf.Manifold, zone: FunctionalZone, film_mm: float = 1.0) -> Optional[mf.Manifold]:
    """Cutter of a keep_out zone with its declared size, plus the thin film left where the zone opens at a surface.

    A zone that ends exactly on a face of the body (or a fraction of a millimetre below it) would leave a skin after
    the boolean. Only such skin is removed: every separate piece of material found within `film_mm` beyond an end of
    the zone that starts at this end and is thinner than `film_mm`. Where the material continues, the pocket ends where the spec says.
    """
    cutter = zone_to_manifold(zone, use_hole=False, height_pad=0.0)
    if cutter is None or zone.shape in ("sphere", "ellipsoid"):
        return cutter
    axis = {"x": 0, "y": 1, "z": 2}[zone.axis] if zone.shape not in ("box", "dome") else 2
    half_h = 0.5 * max(1.0, float(zone.height))
    films: List[mf.Manifold] = []
    for side in (-1.0, 1.0):
        if zone.shape == "dome" and side > 0:
            continue                                                  # only the flat bottom of a dome can leave a skin
        end = float(zone.center[axis]) + side * half_h
        shift = [0.0, 0.0, 0.0]
        shift[axis] = side * film_mm
        # material in the layer just beyond the flat end of the zone (same cross-section, `film_mm` thick)
        beyond = cutter.translate(shift) - cutter
        normal = [0.0, 0.0, 0.0]
        normal[axis] = side
        layer = beyond.trim_by_plane(normal, side * end) ^ body
        for piece in layer.decompose() if not layer.is_empty() else ():
            box = piece.bounding_box()
            far, near = (box[3 + axis], box[axis]) if side > 0 else (box[axis], box[3 + axis])
            if piece.volume() > 0.0 and side * (near - end) < 1e-2 and side * (far - end) < film_mm - 1e-3:
                films.append(piece)
    if not films:
        return cutter
    # overlap the zone by a hair so that the film and the pocket leave no coplanar wall between them
    grown = []
    for piece in films:
        for side in (-1.0, 1.0):
            back = [0.0, 0.0, 0.0]
            back[axis] = side * 0.02
            grown.append(piece.translate(back))
        grown.append(piece)
    return cutter + mf.Manifold.batch_boolean(grown, mf.OpType.Add)


def _filter_significant_components(man: mf.Manifold, min_vol_ratio: float = 0.015) -> mf.Manifold:
    """Keep primary solid body and structurally significant parts, removing boolean slivers without filling interior cavities."""
    parts = man.decompose()
    if len(parts) <= 1:
        return man
    vols = [p.volume() for p in parts]
    pos_pairs = [(p, v) for p, v in zip(parts, vols) if v >= 0.0]
    if len(pos_pairs) <= 1:
        return man
    max_idx = int(np.argmax([v for _, v in pos_pairs]))
    max_vol = pos_pairs[max_idx][1]
    threshold = max(min(1.0, max_vol * 0.25), max_vol * min_vol_ratio)
    slivers = [p for idx, (p, v) in enumerate(pos_pairs) if idx != max_idx and v < threshold]
    if not slivers:
        return man
    return man - mf.Manifold.batch_boolean(slivers, mf.OpType.Add)


def resolve_architecture_zones(spec: BionicSpec) -> Tuple[List[FunctionalZone], List[FunctionalZone], float]:
    """Extract & synthesize standardized room cavities, door/window openings, and common floor Z."""
    room_zones: List[FunctionalZone] = []
    openings: List[FunctionalZone] = []

    for z in spec.zones:
        if z.role == "room_cavity":
            dome_z = z.model_copy(
                update={
                    "role": "room_cavity",
                    "shape": "dome",
                    "radius": max(z.radius, 18.0),
                    "hole_radius": max(z.hole_radius if z.hole_radius > 8.0 else z.radius * 0.92, 16.0),
                    "height": max(z.height, 38.0),
                }
            )
            room_zones.append(dome_z)
        elif z.role == "opening":
            openings.append(z.model_copy(update={"role": "opening"}))

    if not room_zones:
        room_zones = [
            FunctionalZone(
                name="salon_main",
                role="room_cavity",
                shape="dome",
                center=(-18.0, 0.0, -4.0),
                radius=38.0,
                hole_radius=34.0,
                height=48.0,
            ),
            FunctionalZone(
                name="lazienka_side",
                role="room_cavity",
                shape="dome",
                center=(38.0, 4.0, -6.0),
                radius=23.0,
                hole_radius=22.0,
                height=42.0,
            ),
        ]

    if not openings:
        r0 = room_zones[0]
        c0 = r0.center
        ry0 = r0.hole_radius if r0.hole_radius > 8.0 else r0.radius
        floor_z = c0[2] - r0.height * 0.5
        openings.append(
            FunctionalZone(
                name="auto_drzwi_wejsciowe",
                role="opening",
                shape="cylinder",
                center=(c0[0], c0[1] - ry0, floor_z + 11.0),
                radius=10.5,
                hole_radius=10.5,
                height=26.0,
                axis="y",
            )
        )
        openings.append(
            FunctionalZone(
                name="auto_okno_front",
                role="opening",
                shape="cylinder",
                center=(c0[0] - r0.radius * 0.55, c0[1] + ry0 * 0.88, c0[2] + 4.0),
                radius=9.5,
                hole_radius=9.5,
                height=28.0,
                axis="y",
            )
        )
        openings.append(
            FunctionalZone(
                name="auto_swietlik",
                role="opening",
                shape="cylinder",
                center=(c0[0], c0[1], c0[2] + r0.height * 0.46),
                radius=8.5,
                hole_radius=8.5,
                height=24.0,
                axis="z",
            )
        )
        if len(room_zones) >= 2:
            r1 = room_zones[1]
            c1 = r1.center
            openings.append(
                FunctionalZone(
                    name="auto_przejscie_lazienka",
                    role="opening",
                    shape="cylinder",
                    center=(0.5 * (c0[0] + c1[0]), 0.5 * (c0[1] + c1[1]), floor_z + 11.0),
                    radius=11.0,
                    hole_radius=11.0,
                    height=40.0,
                    axis="x",
                )
            )

    common_floor_z = min(rz.center[2] - rz.height * 0.5 for rz in room_zones)
    return room_zones, openings, float(common_floor_z)


def apply_precision_cad_finish(
    mesh: trimesh.Trimesh,
    spec: BionicSpec,
    is_arch: bool = False,
    wall_mm: float = 2.4,
    openings: Optional[List[FunctionalZone]] = None,
    common_floor_z: Optional[float] = None,
    voxel_mm: float = 1.0,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """
    Apply curvature-aware manifold subdivision (ultra mode) and exact B-Rep CAD booleans
    (crisp 64-seg bolt holes, seating collars, keep-out pockets, architectural portals & flat base).
    """
    stats: Dict[str, Any] = {
        "cad_precision_applied": False,
        "holes_cut": 0,
        "portals_cut": 0,
        "subdivided": False,
        "flat_base_trimmed": False,
        "flat_base_cut_z_mm": None,
        "flat_base_cut_offset_mm": 0.0,
    }

    man = trimesh_to_manifold(mesh)
    if man is None:
        stats["cad_error"] = "trimesh_to_manifold failed"
        return mesh, stats

    # Optional curvature-interpolated subdivision for Ultra quality before sharp CAD cuts
    if spec.bionic.mesh_quality == "ultra" and 100 < man.num_tri() <= 150_000:
        try:
            ref_level = 2 if man.num_tri() <= 85_000 else 1
            refined = man.smooth_out(min_sharp_angle=48.0, min_smoothness=0.72).refine(ref_level)
            if refined.status() == mf.Error.NoError and not refined.is_empty():
                man = refined
                stats["subdivided"] = True
        except Exception as exc:
            stats["subdivide_warning"] = str(exc)

    if not spec.bionic.exact_cad_booleans:
        out_tm = manifold_to_trimesh(man)
        stats["cad_precision_applied"] = True
        return out_tm, stats

    bbox = man.bounding_box()
    min_z = float(bbox[2])
    max_z = float(bbox[5])

    try:
        if is_arch:
            # 1. Exact B-Rep subtraction of arched doors, round windows, and skylights
            cut_solids: List[mf.Manifold] = []
            for op in (openings or []):
                op_man = zone_to_manifold(
                    op,
                    use_hole=False,
                    height_pad=18.0,
                    portal_arch=(op.shape == "cylinder" and op.axis in ("x", "y")),
                )
                if op_man is not None:
                    cut_solids.append(op_man)
                    stats["portals_cut"] += 1

            for z in spec.zones:
                if z.role == "keep_out":
                    ko = _keep_out_cutter(man, z)
                    if ko is not None:
                        cut_solids.append(ko)

            if cut_solids:
                man = man - mf.Manifold.batch_boolean(cut_solids, mf.OpType.Add)

            # 2. Razor-flat 3D printable architectural foundation slab
            if common_floor_z is not None:
                cut_z = max(min_z + 0.5, common_floor_z - wall_mm * 0.95)
            else:
                cut_z = min_z + 0.8
            man = man.trim_by_plane([0.0, 0.0, 1.0], float(cut_z))
            stats["flat_base_trimmed"] = True
            stats["flat_base_cut_z_mm"] = round(float(cut_z), 3)
            stats["flat_base_cut_offset_mm"] = round(float(cut_z - min_z), 3)
        else:
            # Mechanical / Botanical / Organic CAD Interfaces
            boss_solids: List[mf.Manifold] = []
            cut_solids = []
            ground_zones = get_ground_contact_zones(spec)

            for iz, z in enumerate(spec.zones):
                if z.role in ("anchor", "ground_contact", "load"):
                    if (
                        spec.bionic.archetype != "organic_sculpt"
                        and z.role != "ground_contact"
                        and z.shape == "cylinder"
                        and z.hole_radius > 0.2
                        and z.radius > z.hole_radius + 1.0
                        and getattr(z, "add_solid_boss", None) is not False
                    ):
                        # Precision flat seating collar slightly recessed into organic blend
                        boss_r = max(z.hole_radius + 1.5, z.radius * 0.94)
                        boss = zone_to_manifold(z, radius_override=boss_r, height_pad=0.0)
                        if boss is not None:
                            boss_solids.append(boss)

                    if z.shape == "cylinder" and z.hole_radius > 0.2 and z.radius > z.hole_radius + 0.5:
                        hole_pad = max(12.0, float(z.height) * 0.8)
                        if z.axis == "z":
                            z_bot = float(z.center[2]) - float(z.height) * 0.5 - hole_pad * 0.5
                            z_top = float(z.center[2]) + float(z.height) * 0.5 + hole_pad * 0.5
                            overlapping = [
                                oz
                                for ioz, oz in enumerate(spec.zones)
                                if ioz != iz
                                and oz.role in ("anchor", "ground_contact", "load")
                                and math.hypot(
                                    float(z.center[0]) - float(oz.center[0]),
                                    float(z.center[1]) - float(oz.center[1]),
                                )
                                < float(z.hole_radius) + float(oz.radius) + 2.0
                            ]
                            if z.role in ("anchor", "ground_contact") and not any(
                                float(oz.center[2]) < float(z.center[2]) - 1e-4 for oz in overlapping
                            ):
                                z_bot = min(z_bot, min_z - 4.0)
                            if z.role == "load" and not any(
                                float(oz.center[2]) > float(z.center[2]) + 1e-4 for oz in overlapping
                            ):
                                z_top = max(z_top, max_z + 4.0)
                            hole_zone = z.model_copy(
                                update={
                                    "center": (z.center[0], z.center[1], 0.5 * (z_bot + z_top)),
                                    "height": max(1.0, z_top - z_bot),
                                }
                            )
                            hole = zone_to_manifold(hole_zone, use_hole=True, height_pad=0.0)
                        else:
                            hole = zone_to_manifold(z, use_hole=True, height_pad=hole_pad)
                        if hole is not None:
                            cut_solids.append(_through(man, z, hole, max(4.0, 2.5 * float(voxel_mm))))
                            stats["holes_cut"] += 1

                elif z.role == "keep_out":
                    ko = _keep_out_cutter(man, z)
                    if ko is not None:
                        cut_solids.append(ko)

            if boss_solids:
                man = man + mf.Manifold.batch_boolean(boss_solids, mf.OpType.Add)
            if cut_solids:
                man = man - mf.Manifold.batch_boolean(cut_solids, mf.OpType.Add)

            base_trim = min(0.12, float(voxel_mm) * 0.12)
            if spec.bionic.flat_base_cut:
                cut_z = min_z + base_trim
                if ground_zones:
                    z_ground = get_ground_plane_z(spec, ground_zones)
                    if z_ground is not None:
                        cut_z = min(max(cut_z, float(z_ground)), min_z + max(base_trim, 0.25))
                    stats["ground_contacts_trimmed"] = len(ground_zones)
                man = man.trim_by_plane([0.0, 0.0, 1.0], float(cut_z))
                stats["flat_base_trimmed"] = True
                stats["flat_base_cut_z_mm"] = round(float(cut_z), 3)
                stats["flat_base_cut_offset_mm"] = round(float(cut_z - min_z), 3)

        man = _filter_significant_components(man)
        if man.status() == mf.Error.NoError and not man.is_empty():
            out_tm = manifold_to_trimesh(man)
            stats["cad_precision_applied"] = True
            return out_tm, stats
        stats["cad_error"] = f"Manifold status {man.status()}"
    except Exception as exc:
        stats["cad_error"] = str(exc)

    return mesh, stats
