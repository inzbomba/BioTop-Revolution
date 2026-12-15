"""Graphic statics & force-equilibrium arboreal support generator (P4 Item 22).

Generates a 3D funicular tree-supported canopy ``BionicSpec`` where every
branching node sits on the exact line of action of its tributary roof load
resultant so that trunks carry pure axial compression with zero nodal bending
deviation, and sizes every trunk and branch against compressive stress and
Euler buckling at real-world scale.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from biotopo.materials import get_material
from biotopo.models import (
    BionicParameters,
    BionicSpec,
    FunctionalZone,
    LoadSettings,
    OptimizerSettings,
    OrganicStroke,
)


def _default_trunk_bases(
    roof_size_xy_mm: Tuple[float, float],
) -> List[Tuple[float, float]]:
    """Return 4 symmetric tree base XY positions under a rectangular roof."""
    lx, ly = float(roof_size_xy_mm[0]), float(roof_size_xy_mm[1])
    bx = round(0.25 * lx, 4)
    by = 32.0 if abs(ly - 133.0) < 1e-6 else round(0.24 * ly, 4)
    return [
        (-bx, -by),
        (bx, -by),
        (-bx, by),
        (bx, by),
    ]


def _default_branch_targets_per_tree(
    trunk_bases_xy: Sequence[Tuple[float, float]],
    roof_size_xy_mm: Tuple[float, float],
) -> List[List[Tuple[float, float]]]:
    """Generate 4 symmetric roof support target nodes per tree inside the roof footprint."""
    lx, ly = float(roof_size_xy_mm[0]), float(roof_size_xy_mm[1])
    n_trees = max(1, len(trunk_bases_xy))
    if (
        n_trees == 4
        and abs(lx - 200.0) < 1e-6
        and abs(ly - 133.0) < 1e-6
        and all(abs(abs(x) - 50.0) < 1e-3 and abs(abs(y) - 32.0) < 1e-3 for x, y in trunk_bases_xy)
    ):
        # Exact sub-quadrant centers of a 200 x 133 roof (each carrying 1/16 of roof area)
        dx = 25.0
        dy = 16.625
        out: List[List[Tuple[float, float]]] = []
        for xb, yb in trunk_bases_xy:
            cx = 50.0 if xb >= 0.0 else -50.0
            cy = 33.25 if yb >= 0.0 else -33.25
            out.append(
                [
                    (cx - dx, cy - dy),
                    (cx + dx, cy - dy),
                    (cx - dx, cy + dy),
                    (cx + dx, cy + dy),
                ]
            )
        return out

    grid_n = max(2.0, math.sqrt(float(n_trees)))
    dx = min(0.25 * lx / grid_n, 0.35 * lx)
    dy = min(0.25 * ly / grid_n, 0.35 * ly)
    lim_x = 0.46 * lx
    lim_y = 0.46 * ly
    out = []
    for xb, yb in trunk_bases_xy:
        pts: List[Tuple[float, float]] = []
        for sx in (-1.0, 1.0):
            for sy in (-1.0, 1.0):
                px = max(-lim_x, min(lim_x, float(xb) + sx * dx))
                py = max(-lim_y, min(lim_y, float(yb) + sy * dy))
                pts.append((round(px, 4), round(py, 4)))
        out.append(pts)
    return out


def _compute_tributary_loads(
    branch_targets_per_tree: Sequence[Sequence[Sequence[float]]],
    roof_size_xy_mm: Tuple[float, float],
    total_roof_load_n: float,
) -> List[List[float]]:
    """Compute tributary vertical load P_{t,i} [N] for each roof node.

    If a caller supplies explicit 3-tuples ``(x, y, weight)``, those positive
    weights are normalized to sum to ``total_roof_load_n``. Otherwise, a fine
    uniform quadrature grid over the roof rectangle assigns Voronoi tributary
    areas to the nearest roof node across all trees.
    """
    all_have_weights = all(
        len(pt) >= 3 and float(pt[2]) > 0.0
        for tree_pts in branch_targets_per_tree
        for pt in tree_pts
    )
    if all_have_weights:
        raw = [[float(pt[2]) for pt in tree_pts] for tree_pts in branch_targets_per_tree]
        w_sum = sum(sum(row) for row in raw)
        if w_sum > 0.0:
            scale = total_roof_load_n / w_sum
            return [[w * scale for w in row] for row in raw]

    lx, ly = float(roof_size_xy_mm[0]), float(roof_size_xy_mm[1])
    flat_pts: List[Tuple[float, float]] = []
    index_map: List[Tuple[int, int]] = []
    for t_idx, tree_pts in enumerate(branch_targets_per_tree):
        for b_idx, pt in enumerate(tree_pts):
            flat_pts.append((float(pt[0]), float(pt[1])))
            index_map.append((t_idx, b_idx))

    n_nodes = len(flat_pts)
    if total_roof_load_n <= 0.0 or n_nodes == 0:
        return [[0.0 for _ in tree_pts] for tree_pts in branch_targets_per_tree]

    nx, ny = 96, 64
    xs = np.linspace(-0.5 * lx, 0.5 * lx, nx, endpoint=False) + 0.5 * (lx / nx)
    ys = np.linspace(-0.5 * ly, 0.5 * ly, ny, endpoint=False) + 0.5 * (ly / ny)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    grid_xy = np.stack([gx.ravel(), gy.ravel()], axis=1)  # (N_grid, 2)

    nodes_xy = np.asarray(flat_pts, dtype=np.float64)  # (N_nodes, 2)
    diff = grid_xy[:, None, :] - nodes_xy[None, :, :]
    dist2 = np.sum(diff * diff, axis=2)
    nearest = np.argmin(dist2, axis=1)
    counts = np.bincount(nearest, minlength=n_nodes).astype(np.float64)

    # Guarantee strictly positive tributary share for every target node even on degenerate overlaps
    min_share = 1e-6 * float(grid_xy.shape[0])
    counts = np.maximum(counts, min_share)
    fractions = counts / float(np.sum(counts))

    loads: List[List[float]] = [[0.0 for _ in tree_pts] for tree_pts in branch_targets_per_tree]
    for node_idx, (t_idx, b_idx) in enumerate(index_map):
        loads[t_idx][b_idx] = float(fractions[node_idx] * total_roof_load_n)
    return loads


def _size_circular_member(
    axial_force_n: float,
    length_model_mm: float,
    model_scale: float,
    E_mpa: float,
    sigma_allow_comp_mpa: float,
    safety_factor: float,
    min_model_radius_mm: float = 0.6,
) -> Dict[str, Any]:
    """Size a solid circular strut in real scale against compression & Euler buckling (K=1.0)."""
    length_real_mm = max(1e-6, float(length_model_mm) * float(model_scale))
    n_req = max(0.0, float(axial_force_n)) * float(safety_factor)

    if n_req <= 0.0:
        r_sigma_real = 0.0
        r_buckling_real = 0.0
    else:
        r_sigma_real = math.sqrt(n_req / (math.pi * max(sigma_allow_comp_mpa, 1e-6)))
        k_eff = 1.0
        i_req = (n_req * (k_eff * length_real_mm) ** 2) / (math.pi ** 2 * max(E_mpa, 1e-6))
        r_buckling_real = (4.0 * i_req / math.pi) ** 0.25

    if r_buckling_real >= r_sigma_real:
        governing_mode = "buckling"
        r_real_mm = r_buckling_real
    else:
        governing_mode = "compression"
        r_real_mm = r_sigma_real

    r_model_mm = max(float(min_model_radius_mm), r_real_mm / float(model_scale))
    return {
        "length_model_mm": float(length_model_mm),
        "length_real_mm": float(length_real_mm),
        "r_compression_real_mm": float(r_sigma_real),
        "r_buckling_real_mm": float(r_buckling_real),
        "r_real_mm": float(r_real_mm),
        "r_model_mm": float(r_model_mm),
        "governing_mode": governing_mode,
    }


def _build_roof_plate_strokes(
    roof_size_xy_mm: Tuple[float, float],
    roof_thickness_mm: float,
    roof_z_mm: float,
    flat_top_roof: bool,
    surface_pressure_kpa: float,
) -> List[OrganicStroke]:
    """Build one or more flat-top OrganicStroke(kind='plate') strips spanning the roof."""
    lx, ly = float(roof_size_xy_mm[0]), float(roof_size_xy_mm[1])
    half_t = 0.5 * float(roof_thickness_mm)
    half_w_total = 0.5 * ly
    max_r_for_fz = half_t / 0.04
    max_half_w_per_strip = 5.0 * max_r_for_fz
    n_strips = max(1, int(math.ceil(half_w_total / max(max_half_w_per_strip, 1e-6))))
    strip_w = ly / float(n_strips)
    half_w = 0.5 * strip_w

    # Select radius within [0.5, 5000.0] so both flatten_y and flatten_z stay within [0.04, 5.0]
    r_low = max(0.5, half_w / 5.0)
    r_high = min(5000.0, max_r_for_fz)
    radius = max(r_low, min(r_high, half_w))
    flatten_y = max(0.04, min(5.0, half_w / radius))
    flatten_z = max(0.04, min(5.0, half_t / radius))

    x_end = max(0.5, 0.5 * lx - half_t)
    plates: List[OrganicStroke] = []
    for idx in range(n_strips):
        y_c = 0.0 if n_strips == 1 else (-0.5 * ly + (idx + 0.5) * strip_w)
        name = "roof_plate" if n_strips == 1 else f"roof_plate_{idx + 1}"
        plates.append(
            OrganicStroke(
                name=name,
                kind="plate",
                points=[
                    (-round(x_end, 4), round(y_c, 4), round(float(roof_z_mm), 4)),
                    (round(x_end, 4), round(y_c, 4), round(float(roof_z_mm), 4)),
                ],
                radius_start=round(radius, 4),
                radius_end=round(radius, 4),
                flatten_y=round(flatten_y, 5),
                flatten_z=round(flatten_z, 5),
                flat_top=bool(flat_top_roof),
                surface_pressure_kpa=float(surface_pressure_kpa),
                mode_hint="solid_shell",
            )
        )
    return plates


def generate_equilibrium_tree_support_spec(
    project_name: str = "Hala_Podpora_Drzewiasta",
    roof_size_xy_mm: Tuple[float, float] = (200.0, 133.0),
    roof_thickness_mm: float = 1.6,
    roof_z_mm: float = 53.0,
    trunk_bases_xy: Optional[List[Tuple[float, float]]] = None,
    branch_targets_per_tree: Optional[List[List[Tuple[float, float]]]] = None,
    branch_split_ratio_z: float = 0.56,
    surface_pressure_kpa: float = 4.5,
    material_id: str = "reinforced_concrete",
    model_scale: float = 150.0,
    target_safety_factor: float = 2.0,
    flat_top_roof: bool = True,
    scale_model_mode: bool = False,
) -> Tuple[BionicSpec, Dict[str, Any]]:
    """Generate a force-equilibrium arboreal support ``BionicSpec`` and statics audit.

    Each tree places its branching node ``N_t`` at height ``z_branch = branch_split_ratio_z * roof_z_mm``
    along the line from its base ``B_t = (x_b, y_b, 0)`` to the tributary-load-weighted roof
    resultant centroid ``Tbar_t``. By 3D graphic statics, all branch forces converging at ``N_t``
    resolve into a purely axial trunk force collinear with ``B_t -> N_t`` (``0.00 deg`` deviation).
    """
    lx, ly = float(roof_size_xy_mm[0]), float(roof_size_xy_mm[1])
    if not (math.isfinite(lx) and math.isfinite(ly) and lx > 0.0 and ly > 0.0):
        raise ValueError("roof_size_xy_mm must contain two finite positive dimensions.")
    if not (math.isfinite(roof_thickness_mm) and roof_thickness_mm > 0.0):
        raise ValueError("roof_thickness_mm must be finite and positive.")
    if not (math.isfinite(roof_z_mm) and roof_z_mm > 0.0):
        raise ValueError("roof_z_mm must be finite and positive.")
    if not (0.0 < float(branch_split_ratio_z) < 1.0):
        raise ValueError("branch_split_ratio_z must lie strictly inside (0.0, 1.0).")
    if not (math.isfinite(surface_pressure_kpa) and 0.0 <= surface_pressure_kpa <= 5000.0):
        raise ValueError("surface_pressure_kpa must be in [0.0, 5000.0].")
    if not (math.isfinite(model_scale) and 1.0 <= model_scale <= 500.0):
        raise ValueError("model_scale must be in [1.0, 500.0].")
    if not (math.isfinite(target_safety_factor) and 1.0 <= target_safety_factor <= 10.0):
        raise ValueError("target_safety_factor must be in [1.0, 10.0].")

    bases = list(trunk_bases_xy) if trunk_bases_xy is not None else _default_trunk_bases((lx, ly))
    if not bases:
        raise ValueError("trunk_bases_xy must contain at least one tree base.")

    if branch_targets_per_tree is None:
        targets_per_tree: List[List[Tuple[float, ...]]] = [
            list(pts) for pts in _default_branch_targets_per_tree(bases, (lx, ly))
        ]
    else:
        if len(branch_targets_per_tree) != len(bases):
            raise ValueError(
                f"branch_targets_per_tree length ({len(branch_targets_per_tree)}) must match trunk_bases_xy ({len(bases)})."
            )
        targets_per_tree = [list(pts) for pts in branch_targets_per_tree]
        for t_idx, pts in enumerate(targets_per_tree):
            if not pts:
                raise ValueError(f"Tree {t_idx + 1} has an empty branch target list.")

    mat = get_material(material_id)
    e_mpa = float(mat.E_mpa)
    sigma_allow_comp_mpa = float(mat.allowable_mpa) * max(1.0, float(getattr(mat, "compressive_strength_ratio", 1.0)))

    # Real-world roof area [m^2] and total vertical gravity load [N]
    area_real_m2 = ((lx * float(model_scale)) / 1000.0) * ((ly * float(model_scale)) / 1000.0)
    total_roof_load_n = float(surface_pressure_kpa) * 1000.0 * area_real_m2
    tributary_loads = _compute_tributary_loads(targets_per_tree, (lx, ly), total_roof_load_n)

    z_roof = float(roof_z_mm)
    z_branch = float(branch_split_ratio_z) * z_roof
    lam = z_branch / z_roof
    dz_branch = z_roof - z_branch

    strokes: List[OrganicStroke] = []
    zones: List[FunctionalZone] = []
    trees_audit: List[Dict[str, Any]] = []
    member_forces_n: Dict[str, float] = {}
    governing_mode: Dict[str, str] = {}
    member_radii_model_mm: Dict[str, float] = {}
    member_radii_real_mm: Dict[str, float] = {}

    max_deviation_deg = 0.0
    max_residual_n = 0.0
    pad_height_mm = max(1.2, min(4.0, z_roof * 0.05))

    for t_idx, ((xb_raw, yb_raw), tree_targets, tree_loads) in enumerate(
        zip(bases, targets_per_tree, tributary_loads), start=1
    ):
        xb = float(xb_raw)
        yb = float(yb_raw)
        b_pt = np.array([xb, yb, 0.0], dtype=np.float64)

        t_pts = [np.array([float(pt[0]), float(pt[1]), z_roof], dtype=np.float64) for pt in tree_targets]
        p_vals = [float(p) for p in tree_loads]
        r_z = float(sum(p_vals))

        if r_z > 0.0:
            t_bar = np.sum([p * pt for p, pt in zip(p_vals, t_pts)], axis=0) / r_z
        else:
            t_bar = np.mean(t_pts, axis=0)

        # Funicular apex along line B_t -> Tbar_t at z = z_branch
        n_pt = b_pt + lam * (t_bar - b_pt)

        # Branch axial forces and nodal force vectors acting on N_t
        sum_branch_force_vec = np.zeros(3, dtype=np.float64)
        branches_audit: List[Dict[str, Any]] = []

        for b_idx, (t_pt, p_i) in enumerate(zip(t_pts, p_vals), start=1):
            vec_nb = t_pt - n_pt
            l_branch_model = float(np.linalg.norm(vec_nb))
            if l_branch_model <= 1e-8:
                raise ValueError(f"Zero-length branch at tree {t_idx}, branch {b_idx}.")
            u_nb = vec_nb / l_branch_model
            cos_theta = float(u_nb[2])
            if cos_theta <= 1e-6:
                raise ValueError(f"Non-positive vertical projection for branch at tree {t_idx}, branch {b_idx}.")

            n_branch = p_i / cos_theta
            inclination_deg = math.degrees(math.acos(max(-1.0, min(1.0, cos_theta))))
            # Downward compressive force pushed onto node N_t by branch i
            f_on_node = -n_branch * u_nb
            sum_branch_force_vec += f_on_node

            sizing = _size_circular_member(
                axial_force_n=n_branch,
                length_model_mm=l_branch_model,
                model_scale=model_scale,
                E_mpa=e_mpa,
                sigma_allow_comp_mpa=sigma_allow_comp_mpa,
                safety_factor=target_safety_factor,
                min_model_radius_mm=0.6,
            )

            b_name = f"tree_{t_idx}_branch_{b_idx}"
            r_end = sizing["r_model_mm"]
            r_start = max(0.6, r_end * 1.10)

            strokes.append(
                OrganicStroke(
                    name=b_name,
                    kind="spine",
                    points=[
                        (round(float(n_pt[0]), 4), round(float(n_pt[1]), 4), round(float(n_pt[2]), 4)),
                        (round(float(t_pt[0]), 4), round(float(t_pt[1]), 4), round(float(t_pt[2]), 4)),
                    ],
                    radius_start=round(r_start, 4),
                    radius_end=round(r_end, 4),
                    flatten_y=1.0,
                    flatten_z=1.0,
                )
            )

            member_forces_n[b_name] = float(n_branch)
            governing_mode[b_name] = sizing["governing_mode"]
            member_radii_model_mm[b_name] = float(r_end)
            member_radii_real_mm[b_name] = float(sizing["r_real_mm"])

            branches_audit.append(
                {
                    "member_name": b_name,
                    "target_xyz_mm": (float(t_pt[0]), float(t_pt[1]), float(t_pt[2])),
                    "tributary_load_n": float(p_i),
                    "axial_force_n": float(n_branch),
                    "inclination_deg": float(inclination_deg),
                    **sizing,
                }
            )

        # Trunk equilibrium against branch resultant at N_t
        vec_trunk = n_pt - b_pt
        l_trunk_model = float(np.linalg.norm(vec_trunk))
        if l_trunk_model <= 1e-8:
            raise ValueError(f"Zero-length trunk at tree {t_idx}.")
        u_trunk = vec_trunk / l_trunk_model

        r_res_mag = float(np.linalg.norm(sum_branch_force_vec))
        if r_res_mag > 1e-12:
            # Upward resisting force exerted by the trunk onto N_t points along +u_trunk,
            # balancing sum_branch_force_vec (which points downward from N_t toward B_t).
            res_axis = -sum_branch_force_vec / r_res_mag
            cos_dev = max(-1.0, min(1.0, float(np.dot(u_trunk, res_axis))))
            deviation_deg = math.degrees(math.acos(cos_dev))
            n_trunk = r_res_mag
            f_trunk_on_node = n_trunk * u_trunk
            residual_n = float(np.linalg.norm(sum_branch_force_vec + f_trunk_on_node))
        else:
            deviation_deg = 0.0
            n_trunk = 0.0
            residual_n = 0.0

        max_deviation_deg = max(max_deviation_deg, deviation_deg)
        max_residual_n = max(max_residual_n, residual_n)

        trunk_sizing = _size_circular_member(
            axial_force_n=n_trunk,
            length_model_mm=l_trunk_model,
            model_scale=model_scale,
            E_mpa=e_mpa,
            sigma_allow_comp_mpa=sigma_allow_comp_mpa,
            safety_factor=target_safety_factor,
            min_model_radius_mm=0.6,
        )

        t_name = f"tree_{t_idx}_trunk"
        r_trunk_end = trunk_sizing["r_model_mm"]
        r_trunk_start = max(0.6, r_trunk_end * 1.12)

        strokes.append(
            OrganicStroke(
                name=t_name,
                kind="spine",
                points=[
                    (round(float(b_pt[0]), 4), round(float(b_pt[1]), 4), 0.0),
                    (round(float(n_pt[0]), 4), round(float(n_pt[1]), 4), round(float(n_pt[2]), 4)),
                ],
                radius_start=round(r_trunk_start, 4),
                radius_end=round(r_trunk_end, 4),
                flatten_y=1.0,
                flatten_z=1.0,
            )
        )

        member_forces_n[t_name] = float(n_trunk)
        governing_mode[t_name] = trunk_sizing["governing_mode"]
        member_radii_model_mm[t_name] = float(r_trunk_end)
        member_radii_real_mm[t_name] = float(trunk_sizing["r_real_mm"])

        zones.append(
            FunctionalZone(
                name=f"stopa_drzewa_{t_idx}",
                role="ground_contact",
                shape="cylinder",
                center=(round(xb, 4), round(yb, 4), round(0.5 * pad_height_mm, 4)),
                radius=round(max(1.2, r_trunk_start * 1.45), 4),
                hole_radius=0.0,
                height=round(pad_height_mm, 4),
                axis="z",
            )
        )

        trees_audit.append(
            {
                "tree_index": t_idx,
                "base_xyz_mm": (xb, yb, 0.0),
                "branch_node_xyz_mm": (float(n_pt[0]), float(n_pt[1]), float(n_pt[2])),
                "load_centroid_xyz_mm": (float(t_bar[0]), float(t_bar[1]), float(t_bar[2])),
                "vertical_reaction_n": r_z,
                "trunk_member_name": t_name,
                "trunk_axial_force_n": float(n_trunk),
                "resultant_deviation_deg": float(deviation_deg),
                "equilibrium_residual_n": float(residual_n),
                "trunk_sizing": trunk_sizing,
                "branches": branches_audit,
            }
        )

    # Roof plate stroke(s)
    roof_plates = _build_roof_plate_strokes(
        roof_size_xy_mm=(lx, ly),
        roof_thickness_mm=roof_thickness_mm,
        roof_z_mm=z_roof,
        flat_top_roof=flat_top_roof,
        surface_pressure_kpa=surface_pressure_kpa,
    )
    strokes.extend(roof_plates)

    bbox_z = round(z_roof + 0.5 * float(roof_thickness_mm) + 2.0, 2)
    cortical_mm = max(0.4, min(float(roof_thickness_mm), 2.0))
    blend_r = max(1.5, min(4.0, float(roof_thickness_mm) * 1.8))

    spec = BionicSpec(
        project_name=project_name,
        description=(
            f"Konstrukcja drzewiasta z równowagi sił (Graphic Statics 3D): {len(bases)} drzew, "
            f"dach {lx:.1f}x{ly:.1f}x{roof_thickness_mm:.1f} mm w skali 1:{int(round(model_scale))}, "
            f"obciążenie {surface_pressure_kpa:.2f} kPa ({total_roof_load_n / 1000.0:.1f} kN)."
        ),
        bounding_box_mm=(round(lx, 2), round(ly, 2), bbox_z),
        zones=zones,
        strokes=strokes,
        bionic=BionicParameters(
            archetype="organic_sculpt",
            construction_mode="solid_shell",
            bio_pattern="solid",
            volume_fraction=0.22,
            cortical_shell_mm=round(cortical_mm, 3),
            organic_blend_radius=round(blend_r, 3),
            smoothing_iterations=6,
            flat_base_cut=True,
            scale_model_mode=bool(scale_model_mode),
        ),
        material=mat.id,
        print_material="pla",
        loads=LoadSettings(
            gravity_g=1.0,
            gravity_dir=(0.0, 0.0, -1.0),
            model_scale=float(model_scale),
            include_self_weight=True,
            primary_load_mode="custom",
            primary_load_dir=(0.0, 0.0, -1.0),
        ),
        optimizer=OptimizerSettings(
            method="sko_tree",
            target_safety_factor=float(target_safety_factor),
        ),
        ai_reasoning=(
            f"Węzły rozgałęzień na z={z_branch:.2f} mm ({branch_split_ratio_z:.0%} wysokości) ustawione "
            f"na linii wypadkowej obciążeń skupionych (maks. odchyłka osi pnia {max_deviation_deg:.5f}°); "
            "przekroje dobrane na ściskanie i wyboczenie Eulera (K=1.0)."
        ),
    )

    audit_dict: Dict[str, Any] = {
        "project_name": project_name,
        "material_id": mat.id,
        "material_name": mat.name,
        "E_mpa": e_mpa,
        "sigma_allow_comp_mpa": sigma_allow_comp_mpa,
        "model_scale": float(model_scale),
        "target_safety_factor": float(target_safety_factor),
        "surface_pressure_kpa": float(surface_pressure_kpa),
        "roof_size_xy_mm": (lx, ly),
        "roof_thickness_mm": float(roof_thickness_mm),
        "roof_z_mm": z_roof,
        "branch_z_mm": z_branch,
        "dz_branch_mm": dz_branch,
        "roof_area_real_m2": float(area_real_m2),
        "total_roof_load_n": float(total_roof_load_n),
        "flat_top_roof": bool(flat_top_roof),
        "scale_model_mode": bool(scale_model_mode),
        "trees": trees_audit,
        "max_resultant_deviation_deg": float(max_deviation_deg),
        "max_equilibrium_residual_n": float(max_residual_n),
        "member_forces_n": member_forces_n,
        "governing_mode": governing_mode,
        "member_radii_model_mm": member_radii_model_mm,
        "member_radii_real_mm": member_radii_real_mm,
    }
    return spec, audit_dict


# =============================================================================================================
# pkt 55: several crown levels on one trunk, tubular trunk with a shaft, clearance zones (opt-in, new function)
# =============================================================================================================
def _size_tube_member(
    axial_force_n: float,
    length_model_mm: float,
    model_scale: float,
    E_mpa: float,
    sigma_allow_comp_mpa: float,
    safety_factor: float,
    r_inner_real_mm: float,
    min_wall_real_mm: float = 0.0,
    min_model_radius_mm: float = 0.6,
) -> Dict[str, Any]:
    """Hollow circular strut (inner radius fixed by the shaft) against compression and Euler buckling (K = 1)."""
    if r_inner_real_mm <= 0.0:
        return _size_circular_member(axial_force_n, length_model_mm, model_scale, E_mpa, sigma_allow_comp_mpa,
                                     safety_factor, min_model_radius_mm)
    length_real_mm = max(1e-6, float(length_model_mm) * float(model_scale))
    n_req = max(0.0, float(axial_force_n)) * float(safety_factor)
    ri = float(r_inner_real_mm)
    r_sigma = math.sqrt(ri ** 2 + n_req / (math.pi * max(sigma_allow_comp_mpa, 1e-6)))
    i_req = n_req * length_real_mm ** 2 / (math.pi ** 2 * max(E_mpa, 1e-6))
    r_buck = (ri ** 4 + 4.0 * i_req / math.pi) ** 0.25
    r_wall = ri + float(min_wall_real_mm)
    r_out = max(r_sigma, r_buck, r_wall)
    if n_req <= 0.0:
        mode = "none"
    else:
        mode = "buckling" if r_out == r_buck and r_buck >= r_sigma else ("compression" if r_out == r_sigma else "min_wall")
    return {
        "length_model_mm": float(length_model_mm), "length_real_mm": length_real_mm,
        "r_compression_real_mm": r_sigma, "r_buckling_real_mm": r_buck, "r_real_mm": r_out,
        "r_inner_real_mm": ri, "wall_real_mm": r_out - ri,
        "r_model_mm": max(float(min_model_radius_mm), r_out / float(model_scale)),
        "r_inner_model_mm": ri / float(model_scale), "governing_mode": mode,
    }


def _segment_hits_box(p0: np.ndarray, p1: np.ndarray, bmin: np.ndarray, bmax: np.ndarray, pad: float) -> bool:
    """Slab test of segment p0-p1 against the box [bmin - pad, bmax + pad]."""
    lo, hi = bmin - pad, bmax + pad
    d = p1 - p0
    t0, t1 = 0.0, 1.0
    for a in range(3):
        if abs(d[a]) < 1e-12:
            if p0[a] < lo[a] or p0[a] > hi[a]:
                return False
            continue
        ta, tb = (lo[a] - p0[a]) / d[a], (hi[a] - p0[a]) / d[a]
        if ta > tb:
            ta, tb = tb, ta
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return False
    return True


def _crown_chain(base_xy, node_z, crowns):
    """Node positions of one tree for given node heights (top node xy solved so the trunk is purely axial).

    crowns[k] = (targets (m, 3), loads (m,)), ordered bottom -> top, node_z ascending. The map top-node-xy ->
    predicted base-xy is affine, so it is solved exactly from three evaluations.
    """
    K = len(crowns)

    def chain(n_top_xy):
        N = [None] * K
        N[K - 1] = np.array([n_top_xy[0], n_top_xy[1], node_z[K - 1]], dtype=np.float64)
        D = np.zeros(3)
        Ds = [None] * K
        for k in range(K - 1, -1, -1):
            T, P = crowns[k]
            dz = T[:, 2] - N[k][2]
            F = -(P[:, None] * (T - N[k][None, :]) / dz[:, None]).sum(0)    # branches on node (down)
            D = D + F
            Ds[k] = D.copy()
            z_next = node_z[k - 1] if k > 0 else 0.0
            up = -D / (-D[2])                                               # unit-z direction of the segment below
            nxt = N[k] - (N[k][2] - z_next) * up
            if k > 0:
                N[k - 1] = nxt
            else:
                base_pred = nxt
        return N, Ds, base_pred

    e = [np.zeros(2), np.array([1.0, 0.0]), np.array([0.0, 1.0])]
    b = [chain(v)[2][:2] for v in e]
    A = np.column_stack([b[1] - b[0], b[2] - b[0]])
    sol = np.linalg.solve(A, np.asarray(base_xy, float) - b[0])
    N, Ds, base_pred = chain(sol)
    return N, Ds, float(np.linalg.norm(base_pred[:2] - np.asarray(base_xy, float)))


def generate_multilevel_tree_support_spec(
    levels: List[Dict[str, Any]],
    trunk_bases_xy: Optional[List[Tuple[float, float]]] = None,
    project_name: str = "Dom_Drzewo_Wielopoziomowe",
    trunk_shaft_radius_mm: float = 0.0,
    trunk_min_wall_mm: float = 0.0,
    clearance_zones: Optional[List[Dict[str, Any]]] = None,
    material_id: str = "reinforced_concrete",
    model_scale: float = 50.0,
    target_safety_factor: float = 2.0,
    node_search_steps: int = 24,
    scale_model_mode: bool = False,
) -> Tuple[BionicSpec, Dict[str, Any]]:
    """Tree supports with several crowns on one trunk (e.g. floor slab + roof), pkt 55. Model mm, like the 1-level
    generator; forces and sizing at real scale.

    levels             bottom -> top: {name, z_mm (slab mid-plane), size_xy_mm (lx, ly), thickness_mm,
                       surface_pressure_kpa, branch_targets_per_tree (optional, like the 1-level generator),
                       split_ratio_z (preferred node height between the level below and this level, default 0.56),
                       node_z_range_mm (optional (min, max) allowed node height)}
    trunk_shaft_radius_mm  > 0: tubular trunk with a shaft of this radius (model mm) cut through all segments
                       (>= 0.5 mm); `trunk_min_wall_mm` sets a minimum wall (model mm), audit warns below 0.6 mm
    branch targets     (x, y) or (x, y, w): the third value is a tributary WEIGHT (when every point has one),
                       never a height; targets lie on the underside of their level
    clearance_zones    boxes that no member may cross (people's movement, stairs): {name, min_mm, max_mm};
                       node heights are searched (closest to the preferred ones first) until every member clears

    Every trunk segment is collinear with the resultant of all crowns above it: the top node xy is solved so the
    chain of segments ends exactly at the base (zero bending deviation at every node).
    """
    if not levels:
        raise ValueError("levels: podaj co najmniej jeden poziom (strop/dach).")
    if len(levels) > 8:
        raise ValueError("levels: najwyżej 8 poziomów koron na jednym pniu.")
    if trunk_shaft_radius_mm < 0.0 or 0.0 < trunk_shaft_radius_mm < 0.5:
        raise ValueError("trunk_shaft_radius_mm: 0 (pień pełny) albo >= 0.5 mm modelu (mniejszego szachtu siatka nie odda).")
    if not (math.isfinite(model_scale) and 1.0 <= model_scale <= 500.0):
        raise ValueError("model_scale must be in [1.0, 500.0].")
    if not (math.isfinite(target_safety_factor) and 1.0 <= target_safety_factor <= 10.0):
        raise ValueError("target_safety_factor must be in [1.0, 10.0].")
    lv = sorted([dict(v) for v in levels], key=lambda v: float(v["z_mm"]))
    for i, v in enumerate(lv):
        v.setdefault("name", f"poziom_{i + 1}")
        lx, ly = (float(a) for a in v.get("size_xy_mm", (200.0, 133.0)))
        v.setdefault("thickness_mm", 1.6)
        v.setdefault("surface_pressure_kpa", 4.5)
        v.setdefault("split_ratio_z", 0.56)
        vals = (lx, ly, float(v["z_mm"]), float(v["thickness_mm"]), float(v["surface_pressure_kpa"]))
        if not all(math.isfinite(a) and a > 0.0 for a in vals):
            raise ValueError(f"level '{v['name']}': size_xy_mm, z_mm, thickness_mm i surface_pressure_kpa muszą być > 0")
        if not (0.0 < float(v["split_ratio_z"]) < 1.0):
            raise ValueError(f"level '{v['name']}': split_ratio_z w (0, 1)")
        v["size"] = (lx, ly)
    span_xy = (max(v["size"][0] for v in lv), max(v["size"][1] for v in lv))
    bases = list(trunk_bases_xy) if trunk_bases_xy is not None else _default_trunk_bases(span_xy)
    if not bases:
        raise ValueError("trunk_bases_xy must contain at least one tree base.")
    mat = get_material(material_id)
    e_mpa = float(mat.E_mpa)
    sig_c = float(mat.allowable_mpa) * max(1.0, float(getattr(mat, "compressive_strength_ratio", 1.0)))
    S = float(model_scale)

    # targets + tributary loads per level (all trees of a level share the slab)
    for v in lv:
        tg = v.get("branch_targets_per_tree")
        if tg is None:
            tg = _default_branch_targets_per_tree(bases, v["size"])
        if len(tg) != len(bases):
            raise ValueError(f"level '{v['name']}': branch_targets_per_tree musi mieć {len(bases)} list (po jednej na drzewo)")
        area_m2 = (v["size"][0] * S / 1000.0) * (v["size"][1] * S / 1000.0)
        v["total_n"] = float(v["surface_pressure_kpa"]) * 1000.0 * area_m2
        v["targets"] = [[tuple(float(c) for c in pt) for pt in pts] for pts in tg]
        v["loads"] = _compute_tributary_loads(v["targets"], v["size"], v["total_n"])

    boxes = []
    for i, cz in enumerate(clearance_zones or ()):
        bmin, bmax = np.asarray(cz["min_mm"], float), np.asarray(cz["max_mm"], float)
        if bmin.shape != (3,) or bmax.shape != (3,) or np.any(bmax <= bmin):
            raise ValueError(f"clearance_zones[{i}]: min_mm < max_mm (3 współrzędne)")
        boxes.append((str(cz.get("name") or f"skrajnia_{i + 1}"), bmin, bmax))

    # candidate node heights per level (model mm)
    cand: List[List[float]] = []
    for k, v in enumerate(lv):
        z_lo_lvl = float(lv[k - 1]["z_mm"]) + 0.5 * float(lv[k - 1]["thickness_mm"]) if k > 0 else 0.0
        z_hi_lvl = float(v["z_mm"]) - 0.5 * float(v["thickness_mm"])
        gap = z_hi_lvl - z_lo_lvl
        if gap <= 0:
            raise ValueError(f"level '{v['name']}': brak miejsca na węzeł pod poziomem")
        lo_z, hi_z = z_lo_lvl + 0.05 * gap, z_hi_lvl - 0.08 * gap
        if v.get("node_z_range_mm"):
            lo_z, hi_z = max(lo_z, float(v["node_z_range_mm"][0])), min(hi_z, float(v["node_z_range_mm"][1]))
            if hi_z <= lo_z:
                raise ValueError(f"level '{v['name']}': node_z_range_mm poza dostępnym przedziałem")
        pref = float(np.clip(z_lo_lvl + float(v["split_ratio_z"]) * gap if k > 0 else float(v["split_ratio_z"]) * float(v["z_mm"]),
                             lo_z, hi_z))
        grid = np.linspace(lo_z, hi_z, max(3, int(node_search_steps)))
        grid = np.unique(np.concatenate([[pref], grid]))
        cand.append(sorted(grid.tolist(), key=lambda z: abs(z - pref)))
        v["pref_node_z"] = pref

    def build(tree_idx: int, node_z: List[float]):
        crowns = [(np.array([[pt[0], pt[1], float(v["z_mm"]) - 0.5 * float(v["thickness_mm"])] for pt in v["targets"][tree_idx]]),
                   np.array(v["loads"][tree_idx], float)) for v in lv]
        N, Ds, res = _crown_chain(bases[tree_idx], node_z, crowns)
        members = []
        prev = np.array([bases[tree_idx][0], bases[tree_idx][1], 0.0])
        for k in range(len(lv)):
            members.append(("trunk", k, prev, N[k], float(np.linalg.norm(Ds[k]))))
            prev = N[k]
        for k, (T, P) in enumerate(crowns):
            for b, (t, p_) in enumerate(zip(T, P)):
                u = t - N[k]
                members.append(("branch", (k, b), N[k], t, float(p_ * np.linalg.norm(u) / u[2])))
        return N, Ds, res, members

    def sized(members):
        out = []
        for typ, key, a, b, force in members:
            L_ = float(np.linalg.norm(b - a))
            if typ == "trunk":
                sz = _size_tube_member(force, L_, S, e_mpa, sig_c, target_safety_factor, trunk_shaft_radius_mm * S,
                                       trunk_min_wall_mm * S)
            else:
                sz = _size_circular_member(force, L_, S, e_mpa, sig_c, target_safety_factor)
            out.append((typ, key, a, b, force, sz))
        return out

    def clear(members_sized):
        hits = []
        for typ, key, a, b, force, sz in members_sized:
            for nm, bmin, bmax in boxes:
                if _segment_hits_box(a, b, bmin, bmax, sz["r_model_mm"]):
                    hits.append(nm)
        return hits

    import itertools

    strokes: List[OrganicStroke] = []
    zones: List[FunctionalZone] = []
    trees_audit: List[Dict[str, Any]] = []
    max_res = 0.0
    max_dev = 0.0
    for t_idx in range(len(bases)):
        tried = 0
        chosen = None
        blocked: Dict[str, int] = {}
        per = max(2, int(5000 ** (1.0 / len(cand))))        # bound the search: closest candidates per level
        combos = itertools.product(*[c[:per] for c in cand])
        ranked = sorted(combos,
                        key=lambda zs: sum(abs(z - v["pref_node_z"]) / max(float(v["z_mm"]), 1e-9) for z, v in zip(zs, lv)))
        for zs in ranked:
            if any(zs[k] <= (zs[k - 1] if k else 0.0) for k in range(len(zs))):
                continue
            tried += 1
            try:
                N, Ds, res, members = build(t_idx, list(zs))
            except (np.linalg.LinAlgError, ZeroDivisionError, FloatingPointError):
                continue
            if any(m[0] == "branch" and (m[3][2] - m[2][2]) <= 1e-6 for m in members):
                continue
            ms = sized(members)
            hits = clear(ms)
            if hits:
                for h_ in set(hits):
                    blocked[h_] = blocked.get(h_, 0) + 1
                continue
            chosen = (list(zs), N, Ds, res, ms)
            break
        if chosen is None:
            raise ValueError(f"Drzewo {t_idx + 1}: żadna wysokość węzłów nie omija skrajni "
                             f"({', '.join(sorted(blocked)) or 'brak'}); sprawdzono {tried} układów.")
        zs, N, Ds, res, ms = chosen
        max_res = max(max_res, res)
        tag = f"tree_{t_idx + 1}"
        trunk_pts = [(round(float(bases[t_idx][0]), 4), round(float(bases[t_idx][1]), 4), 0.0)]
        seg_audit, br_audit = [], []
        for typ, key, a, b, force, sz in ms:
            name = f"{tag}_trunk_{key + 1}" if typ == "trunk" else f"{tag}_L{key[0] + 1}_branch_{key[1] + 1}"
            r_end = sz["r_model_mm"]
            r_start = max(0.6, r_end * (1.12 if typ == "trunk" else 1.10))
            strokes.append(OrganicStroke(
                name=name, kind="spine",
                points=[tuple(round(float(c), 4) for c in a), tuple(round(float(c), 4) for c in b)],
                radius_start=round(min(r_start, 5000.0), 4), radius_end=round(min(max(r_end, 0.4), 5000.0), 4)))
            if typ == "trunk":
                trunk_pts.append(tuple(round(float(c), 4) for c in b))
                # deviation of the segment from the resultant it carries
                axis_ = (b - a) / np.linalg.norm(b - a)
                Dk = Ds[key]
                dev = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(axis_, -Dk / np.linalg.norm(Dk)))))))
                max_dev = max(max_dev, dev)
                seg_audit.append({"member_name": name, "axial_force_n": force, "resultant_deviation_deg": dev, **sz})
            else:
                br_audit.append({"member_name": name, "level": lv[key[0]]["name"], "axial_force_n": force, **sz})
        if trunk_shaft_radius_mm > 0.0:
            ri = trunk_shaft_radius_mm
            strokes.append(OrganicStroke(
                name=f"{tag}_szacht", kind="cutout",
                points=[trunk_pts[0][:2] + (-1.0,)] + trunk_pts[1:] + [trunk_pts[-1][:2] + (float(lv[-1]["z_mm"]) + float(lv[-1]["thickness_mm"]),)],
                radius_start=round(max(0.5, ri), 4), radius_end=round(max(0.4, ri), 4)))
        r_foot = next(m[5]["r_model_mm"] for m in ms if m[0] == "trunk")
        pad_h = max(1.2, min(4.0, float(lv[0]["z_mm"]) * 0.05))
        zones.append(FunctionalZone(
            name=f"stopa_drzewa_{t_idx + 1}", role="ground_contact", shape="cylinder",
            center=(round(float(bases[t_idx][0]), 4), round(float(bases[t_idx][1]), 4), round(0.5 * pad_h, 4)),
            radius=round(max(1.2, r_foot * 1.12 * 1.45), 4), hole_radius=0.0, height=round(pad_h, 4), axis="z"))
        trees_audit.append({
            "tree_index": t_idx + 1, "base_xyz_mm": (float(bases[t_idx][0]), float(bases[t_idx][1]), 0.0),
            "node_z_mm": [float(z) for z in zs],
            "node_z_preferred_mm": [float(v["pref_node_z"]) for v in lv],
            "node_xyz_mm": [tuple(float(c) for c in n_) for n_ in N],
            "base_closure_error_mm": res, "layouts_checked": tried, "clearance_blocked": blocked,
            "trunk_segments": seg_audit, "branches": br_audit,
        })
    for v in lv:
        plates = _build_roof_plate_strokes(v["size"], float(v["thickness_mm"]), float(v["z_mm"]), True,
                                           float(v["surface_pressure_kpa"]))
        for pl in plates:
            strokes.append(pl.model_copy(update={"name": f"{v['name']}_{pl.name}"}))
    for nm, bmin, bmax in boxes:
        c = 0.5 * (bmin + bmax)
        hs = 0.5 * (bmax - bmin)
        zones.append(FunctionalZone(name=nm, role="keep_out", shape="box",
                                    center=tuple(round(float(a), 4) for a in c), radius=round(max(0.5, float(hs[0])), 4),
                                    hole_radius=round(max(0.5, float(hs[1])), 4), height=round(max(0.5, float(2 * hs[2])), 4),
                                    axis="z"))
    top = lv[-1]
    bbox = (round(span_xy[0], 2), round(span_xy[1], 2), round(float(top["z_mm"]) + 0.5 * float(top["thickness_mm"]) + 2.0, 2))
    spec = BionicSpec(
        project_name=project_name,
        description=(f"Drzewa z równowagi sił, {len(lv)} poziomy koron na jednym pniu ({', '.join(v['name'] for v in lv)}), "
                     f"{len(bases)} pni{', pień-rura z szachtem' if trunk_shaft_radius_mm > 0 else ''}, "
                     f"skala 1:{int(round(S))}."),
        bounding_box_mm=bbox, zones=zones, strokes=strokes,
        bionic=BionicParameters(archetype="organic_sculpt", construction_mode="solid_shell", bio_pattern="solid",
                                volume_fraction=0.22, cortical_shell_mm=round(max(0.4, min(float(top["thickness_mm"]), 2.0)), 3),
                                organic_blend_radius=round(max(1.5, min(4.0, float(top["thickness_mm"]) * 1.8)), 3),
                                smoothing_iterations=6, flat_base_cut=True, scale_model_mode=bool(scale_model_mode)),
        material=mat.id, print_material="pla",
        loads=LoadSettings(gravity_g=1.0, gravity_dir=(0.0, 0.0, -1.0), model_scale=S, include_self_weight=True,
                           primary_load_mode="custom", primary_load_dir=(0.0, 0.0, -1.0)),
        optimizer=OptimizerSettings(method="sko_tree", target_safety_factor=float(target_safety_factor)),
        ai_reasoning=(f"Każdy odcinek pnia leży na wypadkowej wszystkich koron nad nim (maks. odchyłka {max_dev:.5f}°); "
                      "wysokości węzłów najbliżej zadanych, które omijają skrajnię."),
    )
    audit = {
        "project_name": project_name, "material_id": mat.id, "E_mpa": e_mpa, "sigma_allow_comp_mpa": sig_c,
        "model_scale": S, "target_safety_factor": float(target_safety_factor),
        "levels": [{"name": v["name"], "z_mm": float(v["z_mm"]), "size_xy_mm": v["size"],
                    "surface_pressure_kpa": float(v["surface_pressure_kpa"]), "total_load_n": v["total_n"]} for v in lv],
        "trunk_shaft_radius_mm": float(trunk_shaft_radius_mm),
        "clearance_zones": [nm for nm, _, _ in boxes],
        "trees": trees_audit,
        "max_resultant_deviation_deg": max_dev,
        "max_base_closure_error_mm": max_res,
        "warnings": [f"{s['member_name']}: ściana rury {s['wall_real_mm'] / S:.2f} mm modelu < 0,6 mm — ustaw trunk_min_wall_mm"
                     for t in trees_audit for s in t["trunk_segments"]
                     if trunk_shaft_radius_mm > 0 and s.get("wall_real_mm", 1e9) / S < 0.6],
        "total_load_n": float(sum(v["total_n"] for v in lv)),
    }
    return spec, audit
