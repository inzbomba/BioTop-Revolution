"""Portable compute backend detection and resource guards (GPU / iGPU / CPU / VPS).

Zero hard GPU dependencies: works out-of-the-box on headless VPS/CPU servers, laptops with
integrated GPUs (Intel UHD/Iris/Xe, AMD Radeon Graphics, Apple Silicon), and discrete GPUs
(NVIDIA RTX, AMD RX/PRO, Intel Arc).

Environment variables:
  BIOTOP_COMPUTE_DEVICE   = auto | cpu | gpu  (default: auto)
  BIOTOP_GPU_BACKEND      = auto | wgpu | cuda | opencl  (default: auto)
  BIOTOP_PUBLIC_MODE      = 0 | 1 | true | false  (enables conservative VPS resource caps)
  BIOTOP_MAX_WORKERS      = positive int (overrides worker cap; falls back to BIOTOP_GA_WORKERS)
  BIOTOP_MAX_VOXELS       = positive int (optional cap on voxel budget in get_grid_resolution)
  BIOTOP_MAX_COATING_CELLS= positive int (optional cap on coating audit grid cells)
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

GpuKind = Literal["discrete", "integrated", "none"]
DeviceMode = Literal["cpu", "gpu"]
BackendName = Literal["numpy_cpu", "wgpu", "cupy", "pyopencl"]

PUBLIC_DEFAULT_MAX_VOXELS = 1_200_000
PUBLIC_DEFAULT_MAX_COATING_CELLS = 96 ** 3

_VENDOR_MAP = {
    "0x10de": "NVIDIA",
    "0x1002": "AMD",
    "0x8086": "Intel",
    "0x106b": "Apple",
}

_TRUE_VALUES = {"1", "true", "yes", "on"}


@dataclass
class ComputeProfile:
    requested_device: str
    requested_gpu_backend: str
    active_device: DeviceMode
    active_backend: BackendName
    gpu_detected: bool
    gpu_name: Optional[str]
    gpu_vendor: Optional[str]
    gpu_kind: GpuKind
    gpu_vram_mb: Optional[int]
    gpu_fp32_enabled: bool
    gpu_fp64_fem_enabled: bool
    cpu_count: int
    ram_total_mb: Optional[int]
    public_mode: bool
    max_workers: int
    max_voxels: Optional[int]
    max_coating_cells: Optional[int]
    available_gpu_packages: Dict[str, bool] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_device": self.requested_device,
            "requested_gpu_backend": self.requested_gpu_backend,
            "active_device": self.active_device,
            "active_backend": self.active_backend,
            "gpu_detected": self.gpu_detected,
            "gpu_name": self.gpu_name,
            "gpu_vendor": self.gpu_vendor,
            "gpu_kind": self.gpu_kind,
            "gpu_vram_mb": self.gpu_vram_mb,
            "gpu_fp32_enabled": self.gpu_fp32_enabled,
            "gpu_fp64_fem_enabled": self.gpu_fp64_fem_enabled,
            "cpu_count": self.cpu_count,
            "ram_total_mb": self.ram_total_mb,
            "public_mode": self.public_mode,
            "max_workers": self.max_workers,
            "max_voxels": self.max_voxels,
            "max_coating_cells": self.max_coating_cells,
            "available_gpu_packages": dict(self.available_gpu_packages),
            "notes": list(self.notes),
        }

    def health_summary(self) -> Dict[str, Any]:
        return {
            "device": self.active_device,
            "backend": self.active_backend,
            "public_mode": self.public_mode,
            "cpu_count": self.cpu_count,
            "gpu_detected": self.gpu_detected,
            "gpu_name": self.gpu_name,
            "gpu_kind": self.gpu_kind,
            "max_voxels": self.max_voxels,
        }


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in _TRUE_VALUES


def _parse_positive_int_env(name: str) -> Optional[int]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    try:
        val = int(raw.strip())
    except ValueError:
        return None
    return val if val > 0 else None


def _detect_ram_total_mb() -> Optional[int]:
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return max(1, int(parts[1]) // 1024)
    except OSError:
        pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and page_size > 0:
            return int((pages * page_size) // (1024 * 1024))
    except (AttributeError, ValueError, OSError):
        pass
    return None


def classify_gpu_kind(name: Optional[str], vendor: Optional[str] = None) -> GpuKind:
    """Classify GPU as 'discrete', 'integrated', or 'none' using name and vendor heuristics."""
    nm = (name or "").strip().lower()
    vn = (vendor or "").strip().lower()
    if not nm and not vn:
        return "none"

    discrete_tokens = (
        "rtx", "gtx", "quadro", "tesla", "a100", "a10", "h100", "l4", "l40", "t4", "titan",
        "radeon rx", "radeon pro", "instinct", "firepro",
        "intel arc", "arc a", "arc b", "data center gpu",
    )
    if any(tok in nm for tok in discrete_tokens):
        return "discrete"

    integrated_tokens = (
        "uhd", "hd graphics", "iris", "xe graphics", "integrated",
        "radeon graphics", "vega 8", "vega 7", "vega 6", "vega 3", "radeon(tm) graphics",
        "apple m", "apple gpu", "m1", "m2", "m3", "m4",
    )
    if any(tok in nm for tok in integrated_tokens):
        return "integrated"

    if vn == "nvidia":
        return "discrete"
    if vn == "intel":
        return "integrated"
    if vn == "apple":
        return "integrated"
    if vn == "amd":
        return "integrated" if not nm else "discrete"
    return "none" if not nm else "integrated"


def _probe_gpu_packages() -> Dict[str, bool]:
    pkgs = ("wgpu", "cupy", "pyopencl", "torch", "numba")
    out: Dict[str, bool] = {}
    for p in pkgs:
        try:
            out[p] = importlib.util.find_spec(p) is not None
        except Exception:
            out[p] = False
    return out


def _detect_gpu_hardware() -> Tuple[bool, Optional[str], Optional[str], GpuKind, Optional[int]]:
    """Best-effort hardware probe without importing heavy GPU frameworks or failing on VPS."""
    # 1. Try nvidia-smi (fast, accurate VRAM for NVIDIA discrete GPUs)
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first_line = proc.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            gpu_name = parts[0] if parts else "NVIDIA GPU"
            vram_mb: Optional[int] = None
            if len(parts) >= 2:
                try:
                    vram_mb = int(float(parts[1]))
                except ValueError:
                    vram_mb = None
            return True, gpu_name, "NVIDIA", classify_gpu_kind(gpu_name, "NVIDIA"), vram_mb
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        pass

    # 2. Fallback: Linux DRM sysfs vendor probe (catches AMD/Intel/iGPU without nvidia-smi)
    drm_root = Path("/sys/class/drm")
    if drm_root.is_dir():
        try:
            candidates = sorted(drm_root.glob("card*/device/vendor"))
            for vpath in candidates:
                raw_vendor = vpath.read_text(encoding="utf-8", errors="ignore").strip().lower()
                vendor = _VENDOR_MAP.get(raw_vendor)
                if not vendor:
                    continue
                dev_name = f"{vendor} GPU (DRM)"
                label_file = vpath.parent / "product_name"
                if label_file.is_file():
                    txt = label_file.read_text(encoding="utf-8", errors="ignore").strip()
                    if txt:
                        dev_name = txt
                kind = classify_gpu_kind(dev_name, vendor)
                return True, dev_name, vendor, kind, None
        except OSError:
            pass

    return False, None, None, "none", None


def _select_backend(
    requested_device: str,
    requested_gpu_backend: str,
    available_pkgs: Dict[str, bool],
    gpu_detected: bool,
    gpu_kind: GpuKind,
) -> Tuple[DeviceMode, BackendName, bool, bool, List[str]]:
    notes: List[str] = []
    if requested_device == "cpu":
        notes.append("Wymuszono tryb CPU (BIOTOP_COMPUTE_DEVICE=cpu).")
        return "cpu", "numpy_cpu", False, False, notes

    order_map = {
        "auto": ("wgpu", "cupy", "pyopencl"),
        "wgpu": ("wgpu",),
        "cuda": ("cupy",),
        "opencl": ("pyopencl",),
    }
    candidates = order_map.get(requested_gpu_backend, ("wgpu", "cupy", "pyopencl"))

    chosen_pkg: Optional[BackendName] = None
    if gpu_detected:
        for cand in candidates:
            if available_pkgs.get(cand):
                chosen_pkg = cand  # type: ignore[assignment]
                break

    if chosen_pkg is None:
        if requested_device == "gpu":
            notes.append(
                "Zażądano GPU (BIOTOP_COMPUTE_DEVICE=gpu), ale brak obsługiwanego pakietu lub urządzenia — fallback do CPU."
            )
        elif gpu_detected:
            notes.append(
                "Wykryto GPU, ale brak opcjonalnego pakietu GPU (wgpu / cupy / pyopencl) — aktywny zoptymalizowany CPU (NumPy/SciPy)."
            )
        else:
            notes.append("Brak GPU — aktywny przenośny tryb CPU (NumPy/SciPy, gotowy pod VPS).")
        return "cpu", "numpy_cpu", False, False, notes

    # Integrated GPUs stay strictly FP32-only; sparse FP64 FEM stays on CPU.
    fp32_ok = True
    fp64_fem_ok = False
    if gpu_kind == "integrated":
        notes.append("GPU zintegrowane (iGPU): akceleracja ograniczona do zadań FP32 (SDF/raycasting); MES FP64 zostaje na CPU.")
    else:
        notes.append(
            f"Wykryto dyskretne GPU z pakietem {chosen_pkg}: gotowy tor FP32; rzadki MES FP64 domyślnie zostaje na CPU."
        )
    return "gpu", chosen_pkg, fp32_ok, fp64_fem_ok, notes


_CACHED_PROFILE: Optional[ComputeProfile] = None


def get_compute_profile(refresh: bool = False) -> ComputeProfile:
    """Return cached ComputeProfile for the current process environment."""
    global _CACHED_PROFILE
    if _CACHED_PROFILE is not None and not refresh:
        return _CACHED_PROFILE

    cpu_count = max(1, int(os.cpu_count() or 1))
    ram_mb = _detect_ram_total_mb()
    public_mode = _parse_bool_env("BIOTOP_PUBLIC_MODE", default=False)

    req_dev = (os.getenv("BIOTOP_COMPUTE_DEVICE") or "auto").strip().lower()
    if req_dev not in ("auto", "cpu", "gpu"):
        req_dev = "auto"
    req_backend = (os.getenv("BIOTOP_GPU_BACKEND") or "auto").strip().lower()
    if req_backend not in ("auto", "wgpu", "cuda", "opencl"):
        req_backend = "auto"

    pkgs = _probe_gpu_packages()
    if req_dev == "cpu":
        gpu_detected, gpu_name, gpu_vendor, gpu_kind, gpu_vram = False, None, None, "none", None
    else:
        gpu_detected, gpu_name, gpu_vendor, gpu_kind, gpu_vram = _detect_gpu_hardware()

    active_device, active_backend, fp32_ok, fp64_ok, notes = _select_backend(
        req_dev, req_backend, pkgs, gpu_detected, gpu_kind
    )

    explicit_workers = _parse_positive_int_env("BIOTOP_MAX_WORKERS")
    ga_workers = _parse_positive_int_env("BIOTOP_GA_WORKERS")
    if explicit_workers is not None:
        max_workers = min(cpu_count, explicit_workers)
    elif public_mode:
        max_workers = min(2, max(1, cpu_count // 2))
    elif ga_workers is not None:
        max_workers = min(cpu_count, ga_workers)
    else:
        max_workers = min(4, cpu_count)

    max_voxels = _parse_positive_int_env("BIOTOP_MAX_VOXELS")
    if max_voxels is None and public_mode:
        max_voxels = PUBLIC_DEFAULT_MAX_VOXELS

    max_coating_cells = _parse_positive_int_env("BIOTOP_MAX_COATING_CELLS")
    if max_coating_cells is None and public_mode:
        max_coating_cells = PUBLIC_DEFAULT_MAX_COATING_CELLS

    if public_mode:
        notes.append(
            f"Tryb publiczny VPS (BIOTOP_PUBLIC_MODE=1): limity max_workers={max_workers}, "
            f"max_voxels={max_voxels}, max_coating_cells={max_coating_cells}."
        )

    _CACHED_PROFILE = ComputeProfile(
        requested_device=req_dev,
        requested_gpu_backend=req_backend,
        active_device=active_device,
        active_backend=active_backend,
        gpu_detected=gpu_detected,
        gpu_name=gpu_name,
        gpu_vendor=gpu_vendor,
        gpu_kind=gpu_kind,
        gpu_vram_mb=gpu_vram,
        gpu_fp32_enabled=fp32_ok,
        gpu_fp64_fem_enabled=fp64_ok,
        cpu_count=cpu_count,
        ram_total_mb=ram_mb,
        public_mode=public_mode,
        max_workers=max_workers,
        max_voxels=max_voxels,
        max_coating_cells=max_coating_cells,
        available_gpu_packages=pkgs,
        notes=notes,
    )
    return _CACHED_PROFILE


def apply_voxel_budget_cap(budget: int, max_vox_cap: int) -> Tuple[int, int]:
    """Clamp voxel budget and hard cap when BIOTOP_MAX_VOXELS or BIOTOP_PUBLIC_MODE is set."""
    cap = get_compute_profile().max_voxels
    if cap is None:
        return int(budget), int(max_vox_cap)
    eff_cap = max(32_768, int(cap))
    return min(int(budget), eff_cap), min(int(max_vox_cap), eff_cap)


def resolve_worker_count(requested: Optional[int] = None) -> int:
    """Resolve worker pool size clamped by active ComputeProfile.max_workers."""
    limit = max(1, get_compute_profile().max_workers)
    if requested is None:
        return limit
    return max(1, min(int(requested), limit))
