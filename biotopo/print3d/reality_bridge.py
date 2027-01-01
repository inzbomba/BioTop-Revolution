"""Reality Bridge: 3-in-1 physical calibration coupon generator & measurement compensation."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import manifold3d as mf
import numpy as np
import trimesh

from biotopo.engine.precision import manifold_to_trimesh
from biotopo.models import BionicSpec


def _overhang_step_manifold(
    x_root: float,
    y_center: float,
    y_width: float,
    z_base: float,
    step_height: float,
    angle_deg: float,
) -> mf.Manifold:
    """Create a watertight angled overhang cantilever step rising from `z_base` by `step_height`."""
    overhang_dx = math.tan(math.radians(angle_deg)) * step_height
    spine_w = 2.6
    # Profile in (X, Z) plane extruded along Y
    pts = [
        [x_root, z_base - 0.5],
        [x_root + spine_w, z_base - 0.5],
        [x_root + spine_w + overhang_dx, z_base + step_height],
        [x_root, z_base + step_height],
    ]
    cs = mf.CrossSection([pts])
    # Extrude along +Z in CrossSection coords, then rotate +90 deg around X so +Y_cs becomes +Z
    prism = mf.Manifold.extrude(cs, y_width).translate([0.0, 0.0, -0.5 * y_width])
    prism = prism.rotate([90.0, 0.0, 0.0]).translate([0.0, y_center, 0.0])
    return prism


def _fallback_coupon_trimesh(nominal_wall_mm: float) -> trimesh.Trimesh:
    """Pure-trimesh watertight fallback for the ~65x28x8 mm calibration plate."""
    base = trimesh.creation.box(extents=[65.0, 28.0, 2.2])
    base.apply_translation([0.0, 0.0, 1.1])
    wall = trimesh.creation.box(extents=[18.0, nominal_wall_mm, 5.8])
    wall.apply_translation([-20.0, 4.0, 5.1])
    block = trimesh.creation.box(extents=[20.0, 18.0, 5.8])
    block.apply_translation([2.5, 0.0, 5.1])
    step = trimesh.creation.box(extents=[14.0, 22.0, 5.8])
    step.apply_translation([22.0, 0.0, 5.1])
    combined = trimesh.util.concatenate([base, wall, block, step])
    return combined


def generate_calibration_coupons_mesh(
    spec: BionicSpec,
    profile: Optional[Dict[str, Any]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Generate a ~65x28x8 mm 3-in-1 Reality Bridge calibration plate mesh and report.

    Contains:
    (a) Structural tensile/flex wall gauge matching `spec.bionic.nozzle_mm` & `cortical_shell_mm`
        plus 60 mm XY shrinkage caliper span bosses.
    (b) 3 seam-clearance calibration sockets (0.10, 0.20, 0.30 mm per side around a 4.0 mm gauge peg).
    (c) 3 overhang calibration steps (35°, 45°, 55° from vertical).
    """
    nozzle_mm = float(max(0.15, min(2.0, getattr(spec.bionic, "nozzle_mm", 0.4) or 0.4)))
    if profile and getattr(spec.bionic, "nozzle_mm", None) is None and profile.get("default_nozzle_mm"):
        nozzle_mm = float(profile["default_nozzle_mm"])
    nominal_wall_mm = float(
        max(nozzle_mm * 2.0, min(6.0, getattr(spec.bionic, "cortical_shell_mm", 1.8) or 1.8))
    )
    thin_rib_mm = round(max(nozzle_mm * 2.0, nozzle_mm * 2.08), 2)
    clearances = [0.10, 0.20, 0.30]
    peg_size_mm = 4.0
    overhang_angles = [35.0, 45.0, 55.0]
    nominal_span_mm = 60.0

    mesh: Optional[trimesh.Trimesh] = None
    used_manifold = False

    try:
        plate_w, plate_d, plate_h = 65.0, 28.0, 2.2
        add_parts: List[mf.Manifold] = [
            # Base plate: X in [-32.5, +32.5], Y in [-14, +14], Z in [0.0, 2.2]
            mf.Manifold.cube([plate_w, plate_d, plate_h], center=True).translate([0.0, 0.0, plate_h * 0.5]),
        ]

        # (a) Structural tensile/flex wall gauge + 2-perimeter thin rib + 60 mm caliper span tabs
        # Primary wall gauge fin (top Z = 8.0 mm)
        add_parts.append(
            mf.Manifold.cube([18.0, nominal_wall_mm, 6.2], center=True).translate([-20.0, 5.5, 4.9])
        )
        # Secondary thin-wall 2-perimeter rib (top Z = 6.4 mm)
        add_parts.append(
            mf.Manifold.cube([18.0, thin_rib_mm, 4.6], center=True).translate([-20.0, -4.5, 4.1])
        )
        # 60.0 mm outer-to-outer XY shrinkage caliper reference tabs at X = [-30..-27.5] and [+27.5..+30]
        add_parts.append(
            mf.Manifold.cube([2.5, 7.0, 3.6], center=True).translate([-28.75, -10.5, 3.6])
        )
        add_parts.append(
            mf.Manifold.cube([2.5, 7.0, 3.6], center=True).translate([28.75, -10.5, 3.6])
        )

        # (b) 3 seam-clearance calibration sockets (0.10, 0.20, 0.30 mm) + snap-off 4.0 mm test peg
        # Socket block: X in [-8.5, +12.5] (len 21), Y in [-2.5, +11.5] (width 14), Z in [1.8, 8.0]
        add_parts.append(
            mf.Manifold.cube([21.0, 14.0, 6.2], center=True).translate([2.0, 4.5, 4.9])
        )
        # Snap-off 4.0 x 4.0 mm reference peg anchored to base plate via thin 0.9 mm neck
        add_parts.append(
            mf.Manifold.cube([4.0, 4.0, 5.8], center=True).translate([2.0, -8.5, 4.9])
        )
        add_parts.append(
            mf.Manifold.cube([1.6, 4.0, 1.4], center=True).translate([2.0, -4.5, 2.5])
        )

        # (c) Overhang calibration steps (35°, 45°, 55° from vertical) on X in [+14.5, +31.5]
        y_slots = [-7.5, 0.5, 8.5]
        for ang, yc in zip(overhang_angles, y_slots):
            add_parts.append(
                _overhang_step_manifold(
                    x_root=15.0,
                    y_center=yc,
                    y_width=6.2,
                    z_base=plate_h,
                    step_height=5.8,
                    angle_deg=ang,
                )
            )

        # Subtract 3 square clearance sockets from socket block
        cut_parts: List[mf.Manifold] = []
        socket_xs = [-4.0, 2.0, 8.0]
        for sx, clr in zip(socket_xs, clearances):
            sock_w = peg_size_mm + 2.0 * clr
            cut_parts.append(
                mf.Manifold.cube([sock_w, sock_w, 7.0], center=True).translate([sx, 4.5, 5.5])
            )

        solid = mf.Manifold.batch_boolean(add_parts, mf.OpType.Add)
        cuts = mf.Manifold.batch_boolean(cut_parts, mf.OpType.Add)
        coupon_man = solid - cuts
        if coupon_man.status() == mf.Error.NoError and not coupon_man.is_empty():
            cand = manifold_to_trimesh(coupon_man)
            if len(cand.faces) > 0 and cand.is_watertight:
                mesh = cand
                used_manifold = True
    except Exception:
        mesh = None

    if mesh is None or not mesh.is_watertight:
        mesh = _fallback_coupon_trimesh(nominal_wall_mm)
        used_manifold = False

    extents = [round(float(v), 2) for v in mesh.extents]
    vol_cm3 = round(abs(float(mesh.volume)) / 1000.0, 3) if mesh.is_watertight else 0.0
    profile_id = (
        str(profile.get("id"))
        if isinstance(profile, dict) and profile.get("id")
        else str(getattr(spec.bionic, "printer_profile", "custom"))
    )

    coupon_report: Dict[str, Any] = {
        "dimensions_mm": extents,
        "target_dimensions_mm": [65.0, 28.0, 8.0],
        "nozzle_mm": round(nozzle_mm, 2),
        "nominal_wall_mm": round(nominal_wall_mm, 2),
        "thin_rib_mm": thin_rib_mm,
        "nominal_span_mm": nominal_span_mm,
        "peg_size_mm": peg_size_mm,
        "seam_clearances_mm": clearances,
        "overhang_angles_deg": overhang_angles,
        "profile_id": profile_id,
        "watertight": bool(mesh.is_watertight),
        "volume_cm3": vol_cm3,
        "manifold_boolean_ok": used_manifold,
        "instructions": [
            f"1. Zmierz suwmiarką grubość żebra ściennego (nominał {nominal_wall_mm:.2f} mm) oraz żebra 2-obrysowego ({thin_rib_mm:.2f} mm).",
            f"2. Zmierz rozstaw zewnętrzny między zakładkami kalibracyjnymi na osi X (nominał {nominal_span_mm:.1f} mm) do korekty skurczu XY.",
            "3. Odłam kostkę testową 4.0×4.0 mm i sprawdź, w którym gnieździe (0.10 / 0.20 / 0.30 mm) wchodzi z lekkim oporem.",
            "4. Oceń spód progów zwisów (35°, 45°, 55°) pod kątem czystości warstw bez opadania włókien.",
        ],
    }
    return mesh, coupon_report


GAP_WRITTEN_BY_ITSELF = 0.20      # mm: 1.5.1 saved this number whenever nobody had measured the gap


def measured_seam_gap(record: Dict[str, Any]) -> Tuple[Optional[float], bool]:
    """(gap somebody measured, or None; is there a 0.20 of unknown origin). New records say `seam_clearance_measured`; in an old one 0.20 may have been written by the program itself."""
    raw = record.get("calibrated_seam_clearance_mm")
    if raw is None:
        return None, bool(record.get("seam_clearance_unconfirmed"))
    if record.get("seam_clearance_measured") is True or abs(float(raw) - GAP_WRITTEN_BY_ITSELF) > 1e-6:
        return float(raw), False
    return None, True


def honest_calibration(record: Dict[str, Any]) -> Dict[str, Any]:
    """A saved calibration as it may be shown and used: without a gap nobody is known to have measured. The file stays as it is."""
    gap, doubtful = measured_seam_gap(record)
    return {**record, "calibrated_seam_clearance_mm": gap, "seam_clearance_unconfirmed": True} if doubtful else dict(record)


def compute_reality_calibration(
    measurements: Dict[str, Any],
    nominal_wall_mm: float,
    nominal_span_mm: float = 60.0,
) -> Dict[str, Any]:
    """Compute Reality Bridge printer compensation factors from physical coupon measurements."""
    m = measurements or {}
    nom_wall = max(0.2, float(nominal_wall_mm))
    nom_span = max(5.0, float(nominal_span_mm))

    # 1. Wall thickness offset: positive offset thickens CAD wall when printed wall measures under nominal
    raw_wall = m.get("measured_wall_mm", m.get("actual_wall_mm", m.get("wall_mm")))
    if raw_wall is not None and float(raw_wall) > 0.05:
        meas_wall = float(raw_wall)
        wall_offset = float(np.clip(nom_wall - meas_wall, -1.5, 1.5))
        wall_err = meas_wall - nom_wall
    else:
        meas_wall = nom_wall
        wall_offset = 0.0
        wall_err = 0.0

    # 2. Seam clearance selection (0.10 / 0.20 / 0.30 mm sockets)
    raw_clr = m.get(
        "calibrated_seam_clearance_mm",
        m.get("best_seam_clearance_mm", m.get("seam_clearance_mm", m.get("fit_socket_mm", m.get("clearance_mm")))),
    )
    if raw_clr is not None:
        seam_clr = float(np.clip(float(raw_clr), 0.05, 0.80))
    else:
        seam_clr = None                                                   # not measured: the splitter keeps its own choice

    # 3. XY shrinkage compensation [%]
    raw_span = m.get("measured_span_mm", m.get("actual_span_mm", m.get("span_mm")))
    if raw_span is not None and float(raw_span) > 1.0:
        meas_span = float(raw_span)
        xy_comp_pct = float(np.clip(((nom_span / meas_span) - 1.0) * 100.0, -5.0, 10.0))
    else:
        meas_span = nom_span
        xy_comp_pct = 0.0

    # 4. Measured empirical strength factor (Z-layer / tensile-flex multiplier)
    if m.get("measured_strength_factor") is not None:
        strength_factor = float(m["measured_strength_factor"])
    elif m.get("measured_break_force_n") is not None and m.get("nominal_break_force_n"):
        nom_f = max(1e-3, float(m["nominal_break_force_n"]))
        strength_factor = float(m["measured_break_force_n"]) / nom_f
    elif m.get("strength_rating") is not None:
        rating_map = {
            "weak": 0.72,
            "poor": 0.72,
            "delaminated": 0.68,
            "fair": 0.88,
            "ok": 1.0,
            "nominal": 1.0,
            "good": 1.02,
            "strong": 1.12,
            "excellent": 1.15,
        }
        strength_factor = rating_map.get(str(m["strength_rating"]).lower().strip(), 1.0)
    elif raw_wall is not None and float(raw_wall) > 0.05:
        strength_factor = min(1.08, max(0.55, meas_wall / nom_wall))
    else:
        strength_factor = 1.0

    strength_factor = float(np.clip(strength_factor, 0.25, 2.0))

    result: Dict[str, Any] = {
        "calibrated_wall_offset_mm": round(wall_offset, 4),
        "calibrated_seam_clearance_mm": None if seam_clr is None else round(seam_clr, 3),
        **({} if seam_clr is None else {"seam_clearance_measured": True}),
        "xy_shrinkage_comp_pct": round(xy_comp_pct, 4),
        "measured_strength_factor": round(strength_factor, 3),
        "nominal_wall_mm": round(nom_wall, 3),
        "measured_wall_mm": round(meas_wall, 3),
        "wall_error_mm": round(wall_err, 4),
        "nominal_span_mm": round(nom_span, 2),
        "measured_span_mm": round(meas_span, 2),
        "calibrated_at": datetime.now(timezone.utc).isoformat(),
    }

    raw_oh = m.get("max_clean_overhang_deg", m.get("overhang_limit_deg", m.get("overhang_deg")))
    if raw_oh is not None:
        result["overhang_limit_deg"] = round(float(np.clip(float(raw_oh), 20.0, 85.0)), 1)

    return result


def resolve_active_reality_calibration(
    spec: Any,
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Return clamped active reality_calibration coefficients for print_3d mode (neutral otherwise)."""
    neutral: Dict[str, Any] = {
        "active": False,
        "calibrated_wall_offset_mm": 0.0,
        "calibrated_seam_clearance_mm": None,
        "xy_shrinkage_comp_pct": 0.0,
        "measured_strength_factor": 1.0,
        "overhang_limit_deg": None,
    }
    bionic = getattr(spec, "bionic", None)
    if bionic is None or str(getattr(bionic, "design_scope", "conceptual") or "conceptual") != "print_3d":
        return neutral

    try:
        from biotopo.print3d.profiles import get_printer_profile

        prof = get_printer_profile(getattr(bionic, "printer_profile", None), workspace_dir=workspace_dir)
    except Exception:
        return neutral
    if not isinstance(prof, dict):
        return neutral
    rc = prof.get("reality_calibration")
    if not isinstance(rc, dict) or not rc:
        return neutral

    wall_off = float(np.clip(float(rc.get("calibrated_wall_offset_mm", 0.0) or 0.0), -1.5, 1.5))
    xy_comp = float(np.clip(float(rc.get("xy_shrinkage_comp_pct", 0.0) or 0.0), -3.0, 3.0))
    strength = float(np.clip(float(rc.get("measured_strength_factor", 1.0) or 1.0), 0.25, 2.0))
    raw_seam, unconfirmed = measured_seam_gap(rc)
    seam_clr = float(np.clip(float(raw_seam), 0.0, 1.5)) if raw_seam is not None else None
    raw_oh = rc.get("overhang_limit_deg")
    oh_deg = float(np.clip(float(raw_oh), 15.0, 85.0)) if raw_oh is not None else None

    is_active = (
        abs(wall_off) > 1e-4
        or abs(xy_comp) > 1e-4
        or abs(strength - 1.0) > 1e-4
        or seam_clr is not None
        or oh_deg is not None
    )
    return {
        "active": bool(is_active),
        "calibrated_wall_offset_mm": round(wall_off, 4),
        "calibrated_seam_clearance_mm": round(seam_clr, 3) if seam_clr is not None else None,
        **({"seam_clearance_unconfirmed": True} if unconfirmed else {}),
        "xy_shrinkage_comp_pct": round(xy_comp, 4),
        "measured_strength_factor": round(strength, 3),
        "overhang_limit_deg": round(oh_deg, 1) if oh_deg is not None else None,
    }
