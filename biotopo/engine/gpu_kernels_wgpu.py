"""D12: Portable GPU compute kernels via WebGPU/Vulkan (`wgpu` + WGSL) with automatic CPU fallback.

One WGSL compute codebase runs across NVIDIA (RTX 3060), AMD Radeon, Intel Arc / iGPU, and Apple Silicon.
On headless VPS or machines without `wgpu` (or when `BIOTOP_COMPUTE_DEVICE=cpu`), every entrypoint
transparently falls back to `narrow_band_sdf.capsule_sdf_batch_cpu` / NumPy CPU.
"""

from __future__ import annotations

import threading
from typing import Optional, Tuple

import numpy as np

from biotopo.engine.compute_backend import get_compute_profile
from biotopo.engine.narrow_band_sdf import capsule_sdf_batch_cpu

_LOCK = threading.Lock()
_CACHED_DEVICE = None
_CACHED_INIT_FAILED = False
_CACHED_PIPELINES = {}

_CAPSULE_WGSL = r"""
struct Params {
    n_pts: u32,
    n_seg: u32,
    _pad0: u32,
    _pad1: u32,
};

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> points: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> seg_a: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> seg_b: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> out_dist: array<f32>;

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= params.n_pts) {
        return;
    }
    let p = points[i].xyz;
    var best: f32 = 1e30;
    for (var j: u32 = 0u; j < params.n_seg; j = j + 1u) {
        let a4 = seg_a[j];
        let b4 = seg_b[j];
        let a = a4.xyz;
        let ab = b4.xyz - a;
        let denom = max(dot(ab, ab), 1e-12);
        let t = clamp(dot(p - a, ab) / denom, 0.0, 1.0);
        let d = length(p - (a + t * ab)) - a4.w;
        best = min(best, d);
    }
    out_dist[i] = best;
}
"""

_SPRAY_WGSL = r"""
struct SprayParams {
    n_rays: u32,
    nx: u32,
    ny: u32,
    nz: u32,
    ox: f32,
    oy: f32,
    oz: f32,
    h: f32,
    band: f32,
    lmax: f32,
    max_steps: u32,
    _pad: u32,
};

@group(0) @binding(0) var<uniform> sp: SprayParams;
@group(0) @binding(1) var<storage, read> ray_orig: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> ray_dir: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read> sdf_grid: array<f32>;
@group(0) @binding(4) var<storage, read_write> out_vis: array<u32>;

fn sample_sdf(p: vec3<f32>) -> f32 {
    let fx = (p.x - sp.ox) / sp.h - 0.5;
    let fy = (p.y - sp.oy) / sp.h - 0.5;
    let fz = (p.z - sp.oz) / sp.h - 0.5;
    if (fx < 0.0 || fy < 0.0 || fz < 0.0 ||
        fx > f32(sp.nx - 1u) || fy > f32(sp.ny - 1u) || fz > f32(sp.nz - 1u)) {
        return 1e9;
    }
    let ix = u32(floor(fx));
    let iy = u32(floor(fy));
    let iz = u32(floor(fz));
    let ix1 = min(ix + 1u, sp.nx - 1u);
    let iy1 = min(iy + 1u, sp.ny - 1u);
    let iz1 = min(iz + 1u, sp.nz - 1u);
    let tx = fx - f32(ix);
    let ty = fy - f32(iy);
    let tz = fz - f32(iz);
    let sy = sp.nz;
    let sx = sp.ny * sp.nz;
    let c000 = sdf_grid[ix * sx + iy * sy + iz];
    let c001 = sdf_grid[ix * sx + iy * sy + iz1];
    let c010 = sdf_grid[ix * sx + iy1 * sy + iz];
    let c011 = sdf_grid[ix * sx + iy1 * sy + iz1];
    let c100 = sdf_grid[ix1 * sx + iy * sy + iz];
    let c101 = sdf_grid[ix1 * sx + iy * sy + iz1];
    let c110 = sdf_grid[ix1 * sx + iy1 * sy + iz];
    let c111 = sdf_grid[ix1 * sx + iy1 * sy + iz1];
    let c00 = mix(c000, c001, tz);
    let c01 = mix(c010, c011, tz);
    let c10 = mix(c100, c101, tz);
    let c11 = mix(c110, c111, tz);
    let c0 = mix(c00, c01, ty);
    let c1 = mix(c10, c11, ty);
    return mix(c0, c1, tx);
}

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= sp.n_rays) {
        return;
    }
    let o4 = ray_orig[i];
    let d4 = ray_dir[i];
    let o = o4.xyz;
    let d = d4.xyz;
    let t_skip = o4.w;
    let hi = vec3<f32>(sp.ox + f32(sp.nx) * sp.h, sp.oy + f32(sp.ny) * sp.h, sp.oz + f32(sp.nz) * sp.h);
    var t: f32 = 0.0;
    for (var s: u32 = 0u; s < sp.max_steps; s = s + 1u) {
        let q = o + t * d;
        if (q.x < sp.ox || q.y < sp.oy || q.z < sp.oz || q.x > hi.x || q.y > hi.y || q.z > hi.z || t > sp.lmax) {
            out_vis[i] = 1u;
            return;
        }
        var sv = sample_sdf(q);
        if (abs(sv) > sp.band) {
            sv = sv - sp.h;
        }
        if (sv <= 0.25 * sp.h && t >= t_skip) {
            out_vis[i] = 0u;
            return;
        }
        t = t + max(sv, 0.5 * sp.h);
    }
    out_vis[i] = 1u;
}
"""


def _get_wgpu_device():
    global _CACHED_DEVICE, _CACHED_INIT_FAILED
    prof = get_compute_profile()
    if prof.active_backend != "wgpu" or not prof.gpu_fp32_enabled:
        return None
    if _CACHED_DEVICE is not None:
        return _CACHED_DEVICE
    if _CACHED_INIT_FAILED:
        return None
    with _LOCK:
        if _CACHED_DEVICE is not None:
            return _CACHED_DEVICE
        if _CACHED_INIT_FAILED:
            return None
        try:
            import wgpu  # type: ignore[import-untyped]

            adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
            if adapter is None:
                _CACHED_INIT_FAILED = True
                return None
            _CACHED_DEVICE = adapter.request_device_sync()
            return _CACHED_DEVICE
        except Exception:
            _CACHED_INIT_FAILED = True
            return None


def is_wgpu_compute_ready() -> bool:
    """Return True when a live wgpu compute device is initialized and enabled by ComputeProfile."""
    return _get_wgpu_device() is not None


def _get_pipeline(device, key: str, wgsl_src: str):
    pipe = _CACHED_PIPELINES.get(key)
    if pipe is not None:
        return pipe
    shader = device.create_shader_module(code=wgsl_src)
    pipe = device.create_compute_pipeline(
        layout="auto",
        compute={"module": shader, "entry_point": "main"},
    )
    _CACHED_PIPELINES[key] = pipe
    return pipe


def gpu_capsule_sdf_field(
    points_xyz: np.ndarray,
    seg_a: np.ndarray,
    seg_b: np.ndarray,
    seg_r: np.ndarray,
    *,
    chunk_pts: int = 262_144,
) -> Tuple[np.ndarray, str]:
    """Compute minimum signed capsule distance via wgpu Vulkan/Metal/DX12, falling back to CPU."""
    pts = np.ascontiguousarray(points_xyz, dtype=np.float32)
    a = np.ascontiguousarray(seg_a, dtype=np.float32)
    b = np.ascontiguousarray(seg_b, dtype=np.float32)
    r = np.ascontiguousarray(seg_r, dtype=np.float32)
    n_pts = pts.shape[0]
    n_seg = a.shape[0]
    if n_pts == 0 or n_seg == 0:
        return capsule_sdf_batch_cpu(pts, a, b, r)

    device = _get_wgpu_device()
    if device is None:
        return capsule_sdf_batch_cpu(pts, a, b, r)

    try:
        import wgpu  # type: ignore[import-untyped]

        pipe = _get_pipeline(device, "capsule_sdf", _CAPSULE_WGSL)
        seg_a4 = np.zeros((n_seg, 4), dtype=np.float32)
        seg_a4[:, :3] = a
        seg_a4[:, 3] = r
        seg_b4 = np.zeros((n_seg, 4), dtype=np.float32)
        seg_b4[:, :3] = b

        buf_a = device.create_buffer_with_data(data=seg_a4, usage=wgpu.BufferUsage.STORAGE)
        buf_b = device.create_buffer_with_data(data=seg_b4, usage=wgpu.BufferUsage.STORAGE)

        out = np.empty((n_pts,), dtype=np.float32)
        for s0 in range(0, n_pts, chunk_pts):
            s1 = min(n_pts, s0 + chunk_pts)
            cn = s1 - s0
            pts4 = np.zeros((cn, 4), dtype=np.float32)
            pts4[:, :3] = pts[s0:s1]

            params = np.array([cn, n_seg, 0, 0], dtype=np.uint32)
            buf_p = device.create_buffer_with_data(data=params, usage=wgpu.BufferUsage.UNIFORM)
            buf_pts = device.create_buffer_with_data(data=pts4, usage=wgpu.BufferUsage.STORAGE)
            buf_out = device.create_buffer(
                size=cn * 4, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
            )

            bg = device.create_bind_group(
                layout=pipe.get_bind_group_layout(0),
                entries=[
                    {"binding": 0, "resource": {"buffer": buf_p}},
                    {"binding": 1, "resource": {"buffer": buf_pts}},
                    {"binding": 2, "resource": {"buffer": buf_a}},
                    {"binding": 3, "resource": {"buffer": buf_b}},
                    {"binding": 4, "resource": {"buffer": buf_out}},
                ],
            )
            enc = device.create_command_encoder()
            cp = enc.begin_compute_pass()
            cp.set_pipeline(pipe)
            cp.set_bind_group(0, bg)
            cp.dispatch_workgroups((cn + 63) // 64)
            cp.end()
            device.queue.submit([enc.finish()])
            raw = device.queue.read_buffer(buf_out)
            out[s0:s1] = np.frombuffer(raw, dtype=np.float32)[:cn]
        return out, "wgpu"
    except Exception:
        return capsule_sdf_batch_cpu(pts, a, b, r)


def gpu_spray_visibility_eval(
    ray_origins: np.ndarray,
    ray_dirs: np.ndarray,
    t_skip: np.ndarray,
    grid_sdf: np.ndarray,
    origin_xyz: np.ndarray,
    h_mm: float,
    band_mm: float,
    lmax_mm: float,
    max_steps: int = 200,
    chunk_rays: int = 250_000,
) -> Tuple[Optional[np.ndarray], str]:
    """Sphere-trace spray visibility rays on a 3D float32 SDF grid using wgpu; returns (bool_mask, backend)."""
    device = _get_wgpu_device()
    if device is None:
        return None, "cpu_fallback"
    try:
        import struct
        import wgpu  # type: ignore[import-untyped]

        sdf_f32 = np.ascontiguousarray(grid_sdf, dtype=np.float32)
        nx, ny, nz = sdf_f32.shape
        n_rays = int(ray_origins.shape[0])
        if n_rays == 0:
            return np.zeros((0,), dtype=bool), "wgpu"
        pipe = _get_pipeline(device, "spray_vis", _SPRAY_WGSL)
        buf_sdf = device.create_buffer_with_data(data=sdf_f32.ravel(), usage=wgpu.BufferUsage.STORAGE)
        out = np.zeros((n_rays,), dtype=bool)
        ox, oy, oz = [float(v) for v in origin_xyz]
        for s0 in range(0, n_rays, chunk_rays):
            s1 = min(n_rays, s0 + chunk_rays)
            cn = s1 - s0
            orig4 = np.zeros((cn, 4), dtype=np.float32)
            orig4[:, :3] = ray_origins[s0:s1]
            orig4[:, 3] = t_skip[s0:s1]
            dir4 = np.zeros((cn, 4), dtype=np.float32)
            dir4[:, :3] = ray_dirs[s0:s1]
            params_bytes = struct.pack(
                "<IIIIffffffII",
                cn, nx, ny, nz,
                ox, oy, oz,
                float(h_mm), float(band_mm), float(lmax_mm),
                int(max_steps), 0,
            )
            buf_p = device.create_buffer_with_data(data=params_bytes, usage=wgpu.BufferUsage.UNIFORM)
            buf_o = device.create_buffer_with_data(data=orig4, usage=wgpu.BufferUsage.STORAGE)
            buf_d = device.create_buffer_with_data(data=dir4, usage=wgpu.BufferUsage.STORAGE)
            buf_out = device.create_buffer(
                size=cn * 4, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
            )
            bg = device.create_bind_group(
                layout=pipe.get_bind_group_layout(0),
                entries=[
                    {"binding": 0, "resource": {"buffer": buf_p}},
                    {"binding": 1, "resource": {"buffer": buf_o}},
                    {"binding": 2, "resource": {"buffer": buf_d}},
                    {"binding": 3, "resource": {"buffer": buf_sdf}},
                    {"binding": 4, "resource": {"buffer": buf_out}},
                ],
            )
            enc = device.create_command_encoder()
            cp = enc.begin_compute_pass()
            cp.set_pipeline(pipe)
            cp.set_bind_group(0, bg)
            cp.dispatch_workgroups((cn + 63) // 64)
            cp.end()
            device.queue.submit([enc.finish()])
            raw = device.queue.read_buffer(buf_out)
            out[s0:s1] = np.frombuffer(raw, dtype=np.uint32)[:cn] != 0
        return out, "wgpu"
    except Exception:
        return None, "cpu_fallback"
