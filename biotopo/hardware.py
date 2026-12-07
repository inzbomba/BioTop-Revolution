"""Cross-platform host hardware detection (CPU, RAM) and profile resolution."""

from __future__ import annotations

import ctypes
import functools
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

VALID_HARDWARE_PROFILES = ("local_fast", "local_rtx3060", "high_end_workstation")


def detect_total_ram_gb() -> Optional[float]:
    """Detect total physical host RAM in GiB using stdlib only."""
    try:
        if sys.platform.startswith("linux"):
            meminfo = Path("/proc/meminfo")
            if meminfo.is_file():
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            kb = int(parts[1])
                            return round(kb / (1024.0 * 1024.0), 2)
        elif sys.platform == "darwin":
            proc = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip().isdigit():
                return round(int(proc.stdout.strip()) / (1024.0**3), 2)
        elif sys.platform == "win32":
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return round(stat.ullTotalPhys / (1024.0**3), 2)
    except Exception:
        return None
    return None


def detect_cpu_count() -> int:
    """Return logical CPU thread count (fallback 4)."""
    return int(os.cpu_count() or 4)


@functools.lru_cache(maxsize=1)
def detect_host_hardware() -> Dict[str, Any]:
    """Detect OS, CPU, RAM and recommend hardware_profile & mesh_quality."""
    ram_gb = detect_total_ram_gb()
    cpu_count = detect_cpu_count()

    if ram_gb is not None and ram_gb < 7.0:
        rec_profile, rec_quality, tier_label = "local_fast", "draft", "Eco / Low RAM"
    elif (ram_gb is not None and ram_gb < 12.0) or cpu_count <= 4:
        rec_profile, rec_quality, tier_label = "local_fast", "standard", "Laptop / Compact"
    elif (ram_gb is not None and ram_gb >= 24.0) and cpu_count >= 10:
        rec_profile, rec_quality, tier_label = "high_end_workstation", "high", "Workstation HD"
    else:
        rec_profile, rec_quality, tier_label = "local_rtx3060", "standard", "Balanced"

    env_override = os.getenv("BIOTOPO_HARDWARE_PROFILE", "").strip()
    if env_override in VALID_HARDWARE_PROFILES:
        rec_profile = env_override

    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_count": cpu_count,
        "ram_gb": ram_gb,
        "recommended_hardware_profile": rec_profile,
        "recommended_mesh_quality": rec_quality,
        "tier_label": tier_label,
    }


def resolve_hardware_profile(profile: Optional[str]) -> str:
    """Resolve 'auto' or unknown hardware profile to a concrete solver profile."""
    if profile in VALID_HARDWARE_PROFILES:
        return str(profile)
    env_override = os.getenv("BIOTOPO_HARDWARE_PROFILE", "").strip()
    if env_override in VALID_HARDWARE_PROFILES:
        return env_override
    return str(detect_host_hardware()["recommended_hardware_profile"])
