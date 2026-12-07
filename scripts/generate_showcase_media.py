#!/usr/bin/env python3
"""Generate dark bio-lab showcase media (GIF, H.264 MP4, and Hero PNG) from real BIOTOP FEM & SDF outputs."""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.ndimage import gaussian_filter, zoom
from skimage.measure import marching_cubes
import trimesh

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from biotopo.engine.bionic_sdf import generate_bionic_mesh
from biotopo.engine.preview_renderer import (
    _project_points,
    _view_rotation_matrix,
    render_mesh_view,
)
from biotopo.engine.topo_solver import (
    build_fem_metrics,
    compute_fem_domain_bounds,
    run_fem_analysis_and_optimization,
)
from biotopo.engine.wolff_fields import trace_wolff_streamlines
from biotopo.materials import get_material
from biotopo.models import PRESETS

# Bio-lab theme palette
BG_VOID = (8, 13, 17)         # #080d11
BG_PANEL = (14, 21, 30)       # #0e151e
BG_CARD = (12, 18, 26)        # #0c121a
BORDER_SUBTLE = (28, 44, 58)
EMERALD = (16, 185, 129)      # #10b981
CYAN = (14, 165, 233)         # #0ea5e9
WOLFF_CYAN = (6, 182, 212)    # #06b6d4
AMBER = (245, 158, 11)        # #f59e0b
TEXT_MAIN = (241, 245, 249)   # #f1f5f9
TEXT_MUTED = (148, 163, 184)  # #94a3b8
RENDER_BG_ORIG = np.array([15, 21, 32], dtype=np.uint8)


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _make_biolab_backdrop(
    width: int,
    height: int,
    glow_left: Tuple[int, int, int] = EMERALD,
    glow_right: Tuple[int, int, int] = CYAN,
    grid_step: int = 48,
) -> Image.Image:
    """Create a sleek #080d11 bio-lab backdrop with radial luminescence and faint grid."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = xx / max(1.0, float(width))
    ny = yy / max(1.0, float(height))

    d_left = np.exp(-(((nx - 0.22) / 0.38) ** 2 + ((ny - 0.35) / 0.42) ** 2))
    d_right = np.exp(-(((nx - 0.80) / 0.36) ** 2 + ((ny - 0.62) / 0.45) ** 2))

    canvas = np.zeros((height, width, 3), dtype=np.float32)
    canvas[..., 0] = BG_VOID[0] + 18.0 * d_left * (glow_left[0] / 255.0) + 16.0 * d_right * (glow_right[0] / 255.0)
    canvas[..., 1] = BG_VOID[1] + 22.0 * d_left * (glow_left[1] / 255.0) + 20.0 * d_right * (glow_right[1] / 255.0)
    canvas[..., 2] = BG_VOID[2] + 20.0 * d_left * (glow_left[2] / 255.0) + 26.0 * d_right * (glow_right[2] / 255.0)

    img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)
    grid_col = (14, 24, 32)
    for gx in range(0, width, grid_step):
        draw.line([(gx, 0), (gx, height)], fill=grid_col, width=1)
    for gy in range(0, height, grid_step):
        draw.line([(0, gy), (width, gy)], fill=grid_col, width=1)
    return img


def _restyle_render_to_biolab(render_img: Image.Image, backdrop: Image.Image) -> Image.Image:
    """Replace default preview_renderer studio background with the bio-lab backdrop."""
    arr = np.asarray(render_img.convert("RGB"), dtype=np.uint8)
    bg_arr = np.asarray(backdrop.convert("RGB"), dtype=np.uint8)
    is_orig_bg = np.all(np.abs(arr.astype(np.int16) - RENDER_BG_ORIG[None, None, :]) <= 2, axis=-1)
    out = np.where(is_orig_bg[..., None], bg_arr, arr)
    return Image.fromarray(out, mode="RGB")


def _compute_view_projection(
    mesh: Optional[trimesh.Trimesh],
    bounds_mm: Optional[Tuple[float, float, float]],
    elev_deg: float,
    azim_deg: float,
    width: int,
    height: int,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """Mirror render_mesh_view camera framing so 3D overlays align pixel-for-pixel."""
    rot = _view_rotation_matrix(elev_deg, azim_deg)
    pts_for_bounds: List[np.ndarray] = []
    if mesh is not None and len(getattr(mesh, "vertices", [])) > 0:
        pts_for_bounds.append(mesh.bounds)
    if bounds_mm is not None:
        hx, hy, hz = [float(b) * 0.5 for b in bounds_mm]
        pts_for_bounds.append(np.array([[-hx, -hy, -hz], [hx, hy, hz]], dtype=np.float32))
    stacked = np.vstack(pts_for_bounds)
    bmin = stacked.min(axis=0).astype(np.float32)
    bmax = stacked.max(axis=0).astype(np.float32)
    center = ((bmin + bmax) * 0.5).astype(np.float32)
    corners = np.array(
        [
            [bmin[0], bmin[1], bmin[2]], [bmax[0], bmin[1], bmin[2]],
            [bmin[0], bmax[1], bmin[2]], [bmax[0], bmax[1], bmin[2]],
            [bmin[0], bmin[1], bmax[2]], [bmax[0], bmin[1], bmax[2]],
            [bmin[0], bmax[1], bmax[2]], [bmax[0], bmax[1], bmax[2]],
        ],
        dtype=np.float32,
    )
    cam_corners = (corners - center[None, :]) @ rot.T
    span_u = max(1e-3, float(cam_corners[:, 0].max() - cam_corners[:, 0].min()))
    span_v = max(1e-3, float(cam_corners[:, 1].max() - cam_corners[:, 1].min()))
    scale = min((width * 0.78) / span_u, (height * 0.74) / span_v)
    return rot, center, scale


def _voxel_field_to_mesh(
    xphys_3d: np.ndarray,
    fem_bounds: Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]],
    iso_level: float = 0.28,
) -> Optional[trimesh.Trimesh]:
    """Convert a 3D density field into a smooth Marching Cubes mesh in world coordinates."""
    upsampled = zoom(np.asarray(xphys_3d, dtype=np.float32), (2, 2, 2), order=1)
    smoothed = gaussian_filter(upsampled, sigma=0.65)
    padded = np.pad(smoothed, pad_width=1, mode="constant", constant_values=0.0)
    vmax = float(padded.max())
    if vmax <= 0.05:
        return None
    level = min(iso_level, vmax * 0.65)
    verts, faces, _, _ = marching_cubes(padded, level=level)
    if len(faces) == 0:
        return None

    (x0, x1), (y0, y1), (z0, z1) = fem_bounds
    sx, sy, sz = upsampled.shape
    # Account for pad_width=1
    vx = x0 + ((verts[:, 0] - 0.5) / max(sx, 1)) * (x1 - x0)
    vy = y0 + ((verts[:, 1] - 0.5) / max(sy, 1)) * (y1 - y0)
    vz = z0 + ((verts[:, 2] - 0.5) / max(sz, 1)) * (z1 - z0)
    world_verts = np.column_stack([vx, vy, vz]).astype(np.float32)
    m = trimesh.Trimesh(vertices=world_verts, faces=faces, process=False)
    rgba = np.array([22, 196, 142, 255], dtype=np.uint8)
    m.visual.face_colors = np.tile(rgba, (len(m.faces), 1))
    return m


def _overlay_wolff_streamlines(
    base_img: Image.Image,
    wolff_data: Dict[str, Any],
    rot: np.ndarray,
    center: np.ndarray,
    scale: float,
    line_width: int = 2,
    pulse_phase: Optional[float] = None,
) -> Image.Image:
    """Project and composite glowing 3D Wolff Principal Stress Streamlines onto an image."""
    w, h = base_img.size
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    core_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(glow_layer)
    c_draw = ImageDraw.Draw(core_layer)

    lines = wolff_data.get("lines") or []
    projected_lines: List[Tuple[float, str, List[Tuple[float, float]]]] = []
    for ln in lines:
        pts = np.asarray(ln.get("points") or [], dtype=np.float32)
        if len(pts) < 2:
            continue
        u, v, zcam = _project_points(pts, rot, center, scale, w, h)
        xy = [(float(u[i]), float(v[i])) for i in range(len(pts))]
        mean_z = float(np.mean(zcam))
        projected_lines.append((mean_z, str(ln.get("mode", "tension")), xy))

    # Draw far-to-near for clean 3D depth layering
    projected_lines.sort(key=lambda item: item[0])
    for idx, (_, mode, xy) in enumerate(projected_lines):
        if mode == "tension":
            glow_col = (*AMBER, 130)
            core_col = (253, 210, 96, 235)
            bead_col = (255, 243, 196, 255)
        else:
            glow_col = (*CYAN, 130)
            core_col = (103, 232, 249, 235)
            bead_col = (224, 247, 255, 255)

        g_draw.line(xy, fill=glow_col, width=line_width + 3)
        c_draw.line(xy, fill=core_col, width=line_width)

        # Animated pulse bead traveling along streamline
        if pulse_phase is not None and len(xy) >= 2:
            t_pos = (pulse_phase + idx * 0.17) % 1.0
            seg_f = t_pos * (len(xy) - 1)
            s_i = min(len(xy) - 2, int(seg_f))
            frac = seg_f - s_i
            bx = xy[s_i][0] * (1.0 - frac) + xy[s_i + 1][0] * frac
            by = xy[s_i][1] * (1.0 - frac) + xy[s_i + 1][1] * frac
            r_glow = 4.5
            r_core = 2.4
            g_draw.ellipse((bx - r_glow, by - r_glow, bx + r_glow, by + r_glow), fill=(*core_col[:3], 190))
            c_draw.ellipse((bx - r_core, by - r_core, bx + r_core, by + r_core), fill=bead_col)

    glow_blurred = glow_layer.filter(ImageFilter.GaussianBlur(radius=2.2))
    out = Image.alpha_composite(base_img.convert("RGBA"), glow_blurred)
    out = Image.alpha_composite(out, core_layer)
    return out.convert("RGB")


def _encode_gif_and_mp4(
    frames: List[Image.Image],
    gif_path: Path,
    mp4_path: Path,
    fps: int = 10,
) -> None:
    """Save optimized PIL GIF and H.264 yuv420p MP4 via ffmpeg subprocess."""
    gif_path.parent.mkdir(parents=True, exist_ok=True)
    duration_ms = max(40, int(round(1000.0 / max(1, fps))))

    pal_frames = [
        fr.convert("P", palette=Image.Palette.ADAPTIVE, colors=192)
        for fr in frames
    ]
    pal_frames[0].save(
        gif_path,
        save_all=True,
        append_images=pal_frames[1:],
        duration=duration_ms,
        loop=0,
        optimize=True,
    )

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary not found in PATH")

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for idx, fr in enumerate(frames):
            fr.save(tmp_path / f"frame_{idx:04d}.png", format="PNG")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-framerate",
            str(fps),
            "-i",
            str(tmp_path / "frame_%04d.png"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-level",
            "4.0",
            "-crf",
            "18",
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            str(mp4_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _draw_hud_chrome(
    canvas: Image.Image,
    title: str,
    badge_text: str,
    footer_left: str,
    footer_right: str,
    progress_frac: Optional[float] = None,
    accent: Tuple[int, int, int] = EMERALD,
) -> None:
    """Draw crisp dark bio-lab top and bottom HUD bars onto a 960x540 frame."""
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    font_title = _load_font(16, bold=True)
    font_badge = _load_font(12, bold=True)
    font_hud = _load_font(13, bold=False)

    # Top HUD bar
    draw.rectangle((0, 0, w, 46), fill=BG_PANEL)
    draw.line([(0, 46), (w, 46)], fill=BORDER_SUBTLE, width=1)
    draw.ellipse((14, 17, 24, 27), fill=accent)
    draw.text((32, 13), title, fill=TEXT_MAIN, font=font_title)

    bw = int(draw.textbbox((0, 0), badge_text, font=font_badge)[2]) + 18
    bx0 = w - bw - 14
    draw.rounded_rectangle((bx0, 10, w - 14, 36), radius=6, fill=(14, 34, 38), outline=accent, width=1)
    draw.text((bx0 + 9, 16), badge_text, fill=accent, font=font_badge)

    # Bottom HUD bar
    draw.rectangle((0, h - 54, w, h), fill=BG_PANEL)
    draw.line([(0, h - 54), (w, h - 54)], fill=BORDER_SUBTLE, width=1)
    draw.text((16, h - 42), footer_left, fill=TEXT_MAIN, font=font_hud)
    rw = int(draw.textbbox((0, 0), footer_right, font=font_hud)[2])
    draw.text((w - rw - 16, h - 42), footer_right, fill=TEXT_MUTED, font=font_hud)

    if progress_frac is not None:
        bar_x0, bar_y0, bar_x1, bar_y1 = 16, h - 17, w - 16, h - 10
        draw.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y1), radius=3, fill=(20, 32, 44))
        fill_w = int(round((bar_x1 - bar_x0) * float(np.clip(progress_frac, 0.0, 1.0))))
        if fill_w > 4:
            draw.rounded_rectangle((bar_x0, bar_y0, bar_x0 + fill_w, bar_y1), radius=3, fill=accent)


def _generate_morphogenesis_asset(
    out_dir: Path,
    spec_femur: Any,
    fem_res: Any,
    fem_dims: Tuple[int, int, int],
    hd_mesh: trimesh.Trimesh,
    hd_meta: Dict[str, Any],
) -> None:
    """Build 01_morphogenesis_growth.gif + .mp4 (960x540) from real FEM growth_frames + final HD mesh."""
    width, height = 960, 540
    view_h = height - 100
    fem_bounds = compute_fem_domain_bounds(spec_femur)
    keyframes = fem_res.growth_frames or []
    sf_val = hd_meta.get("safety_factor", "-")
    backdrop = _make_biolab_backdrop(width, view_h, glow_left=EMERALD, glow_right=CYAN)

    # Build smooth frame specs from keyframes
    samples: List[Dict[str, Any]] = []
    if len(keyframes) >= 2:
        sub_steps = 5
        for k in range(len(keyframes) - 1):
            a, b = keyframes[k], keyframes[k + 1]
            xa = np.asarray(a["xphys"], dtype=np.float32).reshape(fem_dims)
            xb = np.asarray(b["xphys"], dtype=np.float32).reshape(fem_dims)
            for s in range(sub_steps):
                t = s / float(sub_steps)
                samples.append({
                    "x3": (1.0 - t) * xa + t * xb,
                    "pct": a["progress_pct"] * (1.0 - t) + b["progress_pct"] * t,
                    "iter": int(round(a["iteration"] * (1.0 - t) + b["iteration"] * t)),
                    "beta": a["beta"] * (1.0 - t) + b["beta"] * t,
                    "vf": a["volfrac"] * (1.0 - t) + b["volfrac"] * t,
                    "comp": a["compliance"] * (1.0 - t) + b["compliance"] * t,
                    "is_hd": False,
                })
        last = keyframes[-1]
        samples.append({
            "x3": np.asarray(last["xphys"], dtype=np.float32).reshape(fem_dims),
            "pct": 100.0,
            "iter": int(last["iteration"]),
            "beta": float(last["beta"]),
            "vf": float(last["volfrac"]),
            "comp": float(last["compliance"]),
            "is_hd": False,
        })
    elif keyframes:
        last = keyframes[0]
        samples.append({
            "x3": np.asarray(last["xphys"], dtype=np.float32).reshape(fem_dims),
            "pct": 100.0,
            "iter": int(last["iteration"]),
            "beta": float(last["beta"]),
            "vf": float(last["volfrac"]),
            "comp": float(last["compliance"]),
            "is_hd": False,
        })

    # Add 10 HD showcase frames at the end so final SDF/Taubin bionic silhouette shines
    last_it = samples[-1]["iter"] if samples else fem_res.iterations
    last_beta = samples[-1]["beta"] if samples else 8.0
    last_vf = samples[-1]["vf"] if samples else float(fem_res.xphys.mean())
    last_comp = samples[-1]["comp"] if samples else fem_res.compliance
    for _ in range(10):
        samples.append({
            "x3": None,
            "pct": 100.0,
            "iter": last_it,
            "beta": last_beta,
            "vf": last_vf,
            "comp": last_comp,
            "is_hd": True,
        })

    frames: List[Image.Image] = []
    n_total = max(1, len(samples) - 1)
    for idx, smp in enumerate(samples):
        azim = 28.0 + (idx / float(n_total)) * 22.0
        elev = 20.0 + 3.0 * math.sin(idx * 0.25)
        if smp["is_hd"]:
            mesh_to_draw = hd_mesh
            base_col = EMERALD
        else:
            mesh_to_draw = _voxel_field_to_mesh(smp["x3"], fem_bounds, iso_level=0.28)
            base_col = (20, 184, 150)

        view_img = render_mesh_view(
            mesh=mesh_to_draw,
            elev_deg=elev,
            azim_deg=azim,
            width=width,
            height=view_h,
            zones=spec_femur.zones,
            bounds_mm=spec_femur.bounding_box_mm,
            base_color=base_col,
        )
        styled_view = _restyle_render_to_biolab(view_img, backdrop)

        canvas = Image.new("RGB", (width, height), BG_VOID)
        canvas.paste(styled_view, (0, 46))

        stage_tag = "STAGE 3 HD B-REP" if smp["is_hd"] else f"FEM MORPH {smp['pct']:4.0f}%"
        f_left = (
            f"Iter: {smp['iter']:02d}/{fem_res.iterations}   |   "
            f"β = {smp['beta']:.1f}   |   "
            f"VolFrac: {smp['vf'] * 100:.1f}%   |   "
            f"Compliance: {smp['comp']:.1f} mJ   |   SF: {sf_val}"
        )
        f_right = "femur_cantilever • Bone Remodeling + SGLD"
        _draw_hud_chrome(
            canvas,
            title="BIOTOP — Creating Instead of 3D Printing | Morphogenesis SGLD + Wolff Law",
            badge_text=stage_tag,
            footer_left=f_left,
            footer_right=f_right,
            progress_frac=smp["pct"] / 100.0,
            accent=EMERALD if not smp["is_hd"] else CYAN,
        )
        frames.append(canvas)

    _encode_gif_and_mp4(
        frames,
        out_dir / "01_morphogenesis_growth.gif",
        out_dir / "01_morphogenesis_growth.mp4",
        fps=8,
    )


def _generate_wolff_turntable_asset(
    out_dir: Path,
    spec_femur: Any,
    hd_mesh: trimesh.Trimesh,
    hd_meta: Dict[str, Any],
    wolff_data: Dict[str, Any],
) -> None:
    """Build 02_wolff_turntable.gif + .mp4 (960x540, 36-frame 360° orbital turntable)."""
    width, height = 960, 540
    view_h = height - 100
    backdrop = _make_biolab_backdrop(width, view_h, glow_left=AMBER, glow_right=CYAN)

    # Neutral dark slate surface copy so glowing Amber/Cyan Wolff streamlines dominate visually
    clean_mesh = hd_mesh.copy()
    clean_mesh.visual = trimesh.visual.ColorVisuals(mesh=clean_mesh)
    clean_mesh.visual.face_colors = np.tile(np.array([72, 116, 136, 255], dtype=np.uint8), (len(clean_mesh.faces), 1))

    t_lines = wolff_data.get("tension_lines", 0)
    c_lines = wolff_data.get("compression_lines", 0)
    align_pct = float(wolff_data.get("mean_alignment_score", 0.0)) * 100.0
    sf_val = hd_meta.get("safety_factor", "-")

    frames: List[Image.Image] = []
    n_frames = 36
    for i in range(n_frames):
        azim = 25.0 + i * (360.0 / n_frames)
        elev = 21.0
        view_img = render_mesh_view(
            mesh=clean_mesh,
            elev_deg=elev,
            azim_deg=azim,
            width=width,
            height=view_h,
            zones=spec_femur.zones,
            bounds_mm=spec_femur.bounding_box_mm,
            base_color=(72, 110, 128),
        )
        styled = _restyle_render_to_biolab(view_img, backdrop)
        rot, center, scale = _compute_view_projection(
            clean_mesh, spec_femur.bounding_box_mm, elev, azim, width, view_h
        )
        overlaid = _overlay_wolff_streamlines(
            styled,
            wolff_data,
            rot,
            center,
            scale,
            line_width=2,
            pulse_phase=i / float(n_frames),
        )

        # Draw subtle Wolff legend pill inside viewport top-left
        v_draw = ImageDraw.Draw(overlaid)
        font_leg = _load_font(12, bold=True)
        v_draw.rounded_rectangle((14, 12, 336, 40), radius=6, fill=(10, 16, 23), outline=BORDER_SUBTLE, width=1)
        v_draw.ellipse((24, 21, 34, 31), fill=AMBER)
        v_draw.text((40, 19), f"Tension ({t_lines})", fill=TEXT_MAIN, font=font_leg)
        v_draw.ellipse((150, 21, 160, 31), fill=WOLFF_CYAN)
        v_draw.text((166, 19), f"Compression ({c_lines})", fill=TEXT_MAIN, font=font_leg)

        canvas = Image.new("RGB", (width, height), BG_VOID)
        canvas.paste(overlaid, (0, 46))

        f_left = (
            f"Tension: {t_lines}  |  Compression: {c_lines}  |  "
            f"Alignment: {align_pct:.1f}%  |  SF: {sf_val}  |  Orbit: {int(round(azim)) % 360:03d}°"
        )
        f_right = "femur_cantilever • RK2 Principal Stress Field"
        _draw_hud_chrome(
            canvas,
            title="BIOTOP — Wolff Principal Stress Streamlines (3D Turntable)",
            badge_text="WOLFF RK2 3D",
            footer_left=f_left,
            footer_right=f_right,
            progress_frac=(i + 1) / float(n_frames),
            accent=AMBER,
        )
        frames.append(canvas)

    _encode_gif_and_mp4(
        frames,
        out_dir / "02_wolff_turntable.gif",
        out_dir / "02_wolff_turntable.mp4",
        fps=10,
    )


def _generate_hero_banner(
    out_dir: Path,
    specimens: List[Dict[str, Any]],
) -> None:
    """Build 1920x1080 dark bio-lab hero banner featuring 3 real BIOTOP specimens & 4 breakthroughs."""
    width, height = 1920, 1080
    banner = _make_biolab_backdrop(width, height, glow_left=EMERALD, glow_right=CYAN, grid_step=64)
    draw = ImageDraw.Draw(banner)

    font_eyebrow = _load_font(18, bold=True)
    font_h1 = _load_font(48, bold=True)
    font_sub = _load_font(22, bold=False)
    font_card_title = _load_font(22, bold=True)
    font_card_meta = _load_font(16, bold=False)
    font_pill_num = _load_font(18, bold=True)
    font_pill_title = _load_font(19, bold=True)
    font_pill_desc = _load_font(15, bold=False)
    font_footer = _load_font(18, bold=True)

    # Top accent line
    draw.rectangle((0, 0, width, 4), fill=EMERALD)

    # Eyebrow pill
    eyebrow = "STWARZARKA ORGANICZNA  •  ZERO-BIAS FIRST-PRINCIPLES ENGINE"
    ew = int(draw.textbbox((0, 0), eyebrow, font=font_eyebrow)[2]) + 32
    draw.rounded_rectangle((64, 34, 64 + ew, 70), radius=18, fill=(13, 35, 34), outline=EMERALD, width=1)
    draw.text((80, 42), eyebrow, fill=EMERALD, font=font_eyebrow)

    # Brand URL badge top-right
    brand_tag = "QuantumIdea.pl  •  QuantumIdea.tech"
    bw = int(draw.textbbox((0, 0), brand_tag, font=font_eyebrow)[2]) + 32
    draw.rounded_rectangle((width - 64 - bw, 34, width - 64, 70), radius=18, fill=(13, 28, 42), outline=CYAN, width=1)
    draw.text((width - 64 - bw + 16, 42), brand_tag, fill=CYAN, font=font_eyebrow)

    # Headline & Subtitle
    draw.text((64, 88), "BIOTOP — Stwarzarka / Creating Instead of 3D Printing", fill=TEXT_MAIN, font=font_h1)
    draw.text(
        (64, 152),
        "Dual-Scale Hex8 FEM  •  SGLD + Pareto MAP-Elites  •  Wolff 3D Streamlines  •  Murray Vascular  •  Formwork & Reality Bridge",
        fill=TEXT_MUTED,
        font=font_sub,
    )

    # 3 Specimen Cards
    card_y0, card_y1 = 204, 756
    card_w = 576
    gap = 32
    start_x = 64
    card_backdrop = _make_biolab_backdrop(card_w - 24, 396, glow_left=EMERALD, glow_right=CYAN, grid_step=40)

    for idx, item in enumerate(specimens):
        cx0 = start_x + idx * (card_w + gap)
        cx1 = cx0 + card_w
        accent = item["accent"]
        draw.rounded_rectangle((cx0, card_y0, cx1, card_y1), radius=16, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        draw.line([(cx0 + 16, card_y0), (cx1 - 16, card_y0)], fill=accent, width=3)

        spec = item["spec"]
        mesh = item["mesh"]
        meta = item["meta"]
        wolff = item.get("wolff")
        elev, azim = item["camera"]

        render_mesh = mesh.copy()
        if item.get("neutral_for_wolff"):
            render_mesh.visual = trimesh.visual.ColorVisuals(mesh=render_mesh)
            render_mesh.visual.face_colors = np.tile(
                np.array([72, 116, 136, 255], dtype=np.uint8), (len(render_mesh.faces), 1)
            )

        view = render_mesh_view(
            mesh=render_mesh,
            elev_deg=elev,
            azim_deg=azim,
            width=card_w - 24,
            height=396,
            zones=spec.zones,
            bounds_mm=spec.bounding_box_mm,
            base_color=item["base_color"],
        )
        styled = _restyle_render_to_biolab(view, card_backdrop)
        if wolff is not None:
            rot, center, scale = _compute_view_projection(
                render_mesh, spec.bounding_box_mm, elev, azim, card_w - 24, 396
            )
            styled = _overlay_wolff_streamlines(styled, wolff, rot, center, scale, line_width=2, pulse_phase=None)

        banner.paste(styled, (cx0 + 12, card_y0 + 12))

        # Card metadata footer
        draw.line([(cx0 + 16, card_y0 + 420), (cx1 - 16, card_y0 + 420)], fill=BORDER_SUBTLE, width=1)
        draw.text((cx0 + 20, card_y0 + 432), item["label"], fill=TEXT_MAIN, font=font_card_title)
        draw.text((cx0 + 20, card_y0 + 466), item["sublabel"], fill=accent, font=font_card_meta)

        mat = get_material(spec.material)
        vol_cm3 = float(meta.get("volume_cm3") or 0.0)
        if vol_cm3 <= 1e-4 and len(mesh.faces) > 0:
            try:
                vol_cm3 = abs(float(mesh.volume)) * 1e-3
            except Exception:
                vol_cm3 = 0.0
        mass_g = meta.get("selected_mass_g")
        if mass_g is None or float(mass_g) <= 0.0:
            mass_g = round(vol_cm3 * mat.density_kg_m3 * 1e-3, 1)
        stats_line = (
            f"SF: {meta.get('safety_factor', '-')}  •  "
            f"Max VM: {meta.get('max_von_mises_mpa', '-')} MPa  •  "
            f"Mass: {mass_g} g  •  "
            f"Faces: {meta.get('faces', len(mesh.faces)):,}"
        )
        draw.text((cx0 + 20, card_y0 + 498), stats_line, fill=TEXT_MUTED, font=font_card_meta)

    # 4 Breakthrough Highlights Strip
    highlights = [
        ("01", "Evo-Pareto & SGLD", "NSGA-II + MAP-Elites + Cosine SGLD break local-minimum symmetry", EMERALD),
        ("02", "Wolff 3D & Timeline", "RK2 principal stress trajectories + live morphogenesis playback", AMBER),
        ("03", "Murray Vascular Trees", "Bifurcating channels (r0³ = r1³ + r2³) + multi-material recipes", CYAN),
        ("04", "Formwork & Reality Bridge", "14 pourable fills + 65×28 mm 3-in-1 printer calibration coupon", EMERALD),
    ]
    hl_y0, hl_y1 = 784, 962
    hl_w = 424
    hl_gap = 32
    for idx, (num, h_title, h_desc, col) in enumerate(highlights):
        hx0 = 64 + idx * (hl_w + hl_gap)
        hx1 = hx0 + hl_w
        draw.rounded_rectangle((hx0, hl_y0, hx1, hl_y1), radius=14, fill=BG_PANEL, outline=BORDER_SUBTLE, width=1)
        draw.rounded_rectangle((hx0 + 18, hl_y0 + 18, hx0 + 62, hl_y0 + 50), radius=8, fill=(18, 34, 42), outline=col, width=1)
        draw.text((hx0 + 28, hl_y0 + 24), num, fill=col, font=font_pill_num)
        draw.text((hx0 + 76, hl_y0 + 23), h_title, fill=TEXT_MAIN, font=font_pill_title)

        # Wrap description into two clean lines
        words = h_desc.split()
        line1, line2 = [], []
        for w_tok in words:
            cand = " ".join(line1 + [w_tok])
            if int(draw.textbbox((0, 0), cand, font=font_pill_desc)[2]) <= hl_w - 40 and not line2:
                line1.append(w_tok)
            else:
                line2.append(w_tok)
        draw.text((hx0 + 20, hl_y0 + 74), " ".join(line1), fill=TEXT_MUTED, font=font_pill_desc)
        if line2:
            draw.text((hx0 + 20, hl_y0 + 98), " ".join(line2), fill=TEXT_MUTED, font=font_pill_desc)

    # Bottom Footer Bar
    draw.rectangle((0, 996, width, height), fill=BG_PANEL)
    draw.line([(0, 996), (width, 996)], fill=BORDER_SUBTLE, width=1)
    draw.text((64, 1026), "QuantumIdea.pl  |  QuantumIdea.tech", fill=EMERALD, font=font_footer)
    center_txt = "Web Studio 3D  •  REST / OpenAPI  •  Python SDK  •  CLI  •  MCP  •  OpenClaw"
    cw = int(draw.textbbox((0, 0), center_txt, font=font_pill_desc)[2])
    draw.text(((width - cw) // 2 - 40, 1029), center_txt, fill=TEXT_MAIN, font=font_pill_desc)
    lic_txt = "Dual-License: PolyForm Noncommercial 1.0.0 / Commercial"
    lw = int(draw.textbbox((0, 0), lic_txt, font=font_pill_desc)[2])
    draw.text((width - lw - 64, 1029), lic_txt, fill=TEXT_MUTED, font=font_pill_desc)

    out_path = out_dir / "03_biotop_hero_banner.png"
    banner.save(out_path, format="PNG", optimize=True)


def main() -> None:
    out_dir = REPO_ROOT / "docs" / "showcase"
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_out:
        tmp_path = Path(tmp_out)

        # 1. Femur Cantilever (Wolff Bone Remodeling + SGLD)
        spec_femur = PRESETS["femur_cantilever"].model_copy(deep=True)
        spec_femur.bionic.hardware_profile = "local_fast"
        spec_femur.bionic.mesh_quality = "standard"
        spec_femur.optimizer.max_iterations = 36
        spec_femur.optimizer.perturbation_strength = 0.15
        fem_femur, dims_femur = run_fem_analysis_and_optimization(spec_femur)
        mesh_femur, meta_femur = generate_bionic_mesh(
            spec_femur, tmp_path / "femur", cached_fem=(fem_femur, *dims_femur)
        )
        bounds_femur = compute_fem_domain_bounds(spec_femur)
        wolff_femur = trace_wolff_streamlines(
            fem_femur.xphys.reshape(dims_femur),
            fem_femur.principal_dirs.reshape(*dims_femur, 3),
            fem_femur.principal_sigmas.reshape(*dims_femur, 3),
            bounds_femur,
            max_lines=48,
        )

        # 2. Arboreal Drone Mount (Mattheck SKO Tree • 6g Dynamic)
        spec_drone = PRESETS["arboreal_drone_mount"].model_copy(deep=True)
        spec_drone.bionic.hardware_profile = "local_fast"
        spec_drone.bionic.mesh_quality = "standard"
        fem_drone, dims_drone = run_fem_analysis_and_optimization(spec_drone)
        mesh_drone, meta_drone = generate_bionic_mesh(
            spec_drone, tmp_path / "drone", cached_fem=(fem_drone, *dims_drone)
        )
        bounds_drone = compute_fem_domain_bounds(spec_drone)
        wolff_drone = trace_wolff_streamlines(
            fem_drone.xphys.reshape(dims_drone),
            fem_drone.principal_dirs.reshape(*dims_drone, 3),
            fem_drone.principal_sigmas.reshape(*dims_drone, 3),
            bounds_drone,
            max_lines=40,
        )

        # 3. Gyroid Aero Bridge (SIMP + Gyroid TPMS)
        spec_bridge = PRESETS["gyroid_aero_bridge"].model_copy(deep=True)
        spec_bridge.bionic.hardware_profile = "local_fast"
        spec_bridge.bionic.mesh_quality = "standard"
        fem_bridge, dims_bridge = run_fem_analysis_and_optimization(spec_bridge)
        mesh_bridge, meta_bridge = generate_bionic_mesh(
            spec_bridge, tmp_path / "bridge", cached_fem=(fem_bridge, *dims_bridge)
        )

        # Generate all showcase media artifacts
        _generate_morphogenesis_asset(out_dir, spec_femur, fem_femur, dims_femur, mesh_femur, meta_femur)
        _generate_wolff_turntable_asset(out_dir, spec_femur, mesh_femur, meta_femur, wolff_femur)
        _generate_hero_banner(
            out_dir,
            [
                {
                    "spec": spec_femur,
                    "mesh": mesh_femur,
                    "meta": meta_femur,
                    "wolff": wolff_femur,
                    "neutral_for_wolff": True,
                    "camera": (22.0, 34.0),
                    "base_color": (72, 110, 128),
                    "label": "femur_cantilever — Wolff Bone Remodeling",
                    "sublabel": "SGLD Annealing + RK2 Principal Stress Trajectories",
                    "accent": AMBER,
                },
                {
                    "spec": spec_drone,
                    "mesh": mesh_drone,
                    "meta": meta_drone,
                    "wolff": wolff_drone,
                    "neutral_for_wolff": False,
                    "camera": (28.0, 42.0),
                    "base_color": EMERALD,
                    "label": "arboreal_drone_mount — SKO Root Canopy",
                    "sublabel": "Mattheck SKO Tree • 6g Simultaneous Flight Load",
                    "accent": EMERALD,
                },
                {
                    "spec": spec_bridge,
                    "mesh": mesh_bridge,
                    "meta": meta_bridge,
                    "wolff": None,
                    "neutral_for_wolff": False,
                    "camera": (24.0, 32.0),
                    "base_color": CYAN,
                    "label": "gyroid_aero_bridge — TPMS Gyroid Arch",
                    "sublabel": "Dual-Scale SIMP + Anisotropic Gyroid Lattice",
                    "accent": CYAN,
                },
            ],
        )

    print("Showcase media generated successfully in", out_dir)


if __name__ == "__main__":
    main()
