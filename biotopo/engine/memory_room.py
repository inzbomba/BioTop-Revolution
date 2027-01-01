"""How much memory this process may still take, on every system, and giving back what it no longer needs."""

from __future__ import annotations

import ctypes
import gc
import os
import sys
from typing import Any, Dict, Optional


def give_back() -> None:
    """Objects in circles are dropped and, on Linux, the freed pages return to the system: without this a loop of many bodies looks larger with every round."""
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):                            # another C library: nothing to do
            pass


def _windows() -> Optional[int]:
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("total", "avail", "total_page", "avail_page", "total_virtual", "avail_virtual", "extended")]

    s = Status()
    s.length = ctypes.sizeof(Status)
    try:
        return int(min(s.avail, s.avail_page)) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None      # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return None


def _meminfo() -> Optional[int]:
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def _number(path: str) -> Optional[int]:
    try:
        with open(path) as fh:
            text = fh.read().strip()
        return None if text == "max" else int(text)
    except (OSError, ValueError):
        return None


def _group(root: str = "/sys/fs/cgroup", where: str = "/proc/self/cgroup") -> Optional[int]:
    """Room below the limit of the service, container or user this process belongs to (cgroup v2). Files kept in the cache are not in the way: the system drops them first."""
    try:
        with open(where) as fh:
            base = root + fh.read().strip().split("::")[-1]
    except OSError:
        return None
    left = None
    while base.startswith(root) and len(base) > len(root):
        limits = [v for v in (_number(os.path.join(base, k)) for k in ("memory.max", "memory.high")) if v is not None]
        used = _number(os.path.join(base, "memory.current"))
        if limits and used is not None:
            cache = 0
            try:
                with open(os.path.join(base, "memory.stat")) as fh:
                    cache = sum(int(line.split()[1]) for line in fh if line.startswith("inactive_file "))
            except (OSError, ValueError):
                pass
            room = max(0, min(limits) - used + cache)
            left = room if left is None else min(left, room)
        base = os.path.dirname(base)
    return left


def _own_limit() -> Optional[int]:
    """`ulimit -v`: what is left of the address space the process was given."""
    try:
        import resource

        most = resource.getrlimit(resource.RLIMIT_AS)[0]
        if most == resource.RLIM_INFINITY:
            return None
        with open("/proc/self/statm") as fh:
            return max(0, most - int(fh.read().split()[0]) * resource.getpagesize())
    except (ImportError, OSError, ValueError):
        return None


def free_bytes() -> Optional[int]:
    """The least of: free memory of the computer, room below the limit of the group, room below the limit of the process. None when the system does not say."""
    rows = [_windows()] if sys.platform == "win32" else [_meminfo(), _group(), _own_limit()]
    known = [r for r in rows if r is not None]
    if not known and hasattr(os, "sysconf"):
        try:
            return int(0.4 * os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))      # macOS: only the size of the memory is known here
        except (ValueError, OSError):
            return None
    return min(known) if known else None


def free_gb(default: float = 16.0) -> float:
    got = free_bytes()
    return default if got is None else got / 1e9


SHARE = 0.6                                                          # of the free memory one calculation may plan to take: the estimates are not exact, and the rest of the computer lives too
BODY_BYTES = 480.0                                                   # per cell of the grid a body is built on, at the peak; measured on a chair of bars and plates in every build (29 December 2026)
LEAST_CELLS = 200_000                                                # a coarser body than this would say nothing about the design


def most_cells(free: Optional[int] = None) -> int:
    """The finest grid a body can be built on without filling the memory."""
    room = free_bytes() if free is None else free
    return 1 << 62 if room is None else max(LEAST_CELLS, int(SHARE * room / BODY_BYTES))


def body_notice(wanted_mm: float, used_mm: float) -> Dict[str, Any]:
    from biotopo.notices import notice, pl_num

    w, u, d = f"{wanted_mm:.1f}", f"{used_mm:.1f}", f"{2 * used_mm:.0f}"
    return notice("body_coarser_for_memory",
                  f"Mało wolnej pamięci: bryła powstała na rzadszej siatce (oczko {pl_num(u)} mm zamiast {pl_num(w)} mm). Części cieńsze niż ok. {d} mm mogą być niedokładne. Zamknij inne programy i zbuduj jeszcze raz.",
                  f"Little free memory: the body was built on a coarser grid (cell {u} mm instead of {w} mm). Parts thinner than about {d} mm may be inexact. Close other programs and build again.")


def check_notice(wanted_mm: float, used_mm: float) -> Dict[str, Any]:
    from biotopo.notices import notice, pl_num

    w, u = f"{wanted_mm:.2f}", f"{used_mm:.2f}"
    return notice("check_coarser_for_memory",
                  f"Mało wolnej pamięci: wytrzymałość policzono na rzadszej siatce ({pl_num(u)} mm zamiast {pl_num(w)} mm), więc wynik jest mniej pewny. Zamknij inne programy i policz jeszcze raz.",
                  f"Little free memory: strength was computed on a coarser grid ({u} mm instead of {w} mm), so the result is less certain. Close other programs and calculate again.")
