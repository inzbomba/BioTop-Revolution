"""How many cores the check may use: all but one, which is left for the screen.

The numbers do not depend on it: work is cut into the same pieces on every computer, only the pieces are shared out differently.
`BIOTOPO_CHECK_THREADS` sets the number by hand.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator


def usable() -> int:
    """Cores this process may run on (a container or `taskset` may allow fewer than the computer has)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):                                # Windows and macOS do not tell
        return max(1, os.cpu_count() or 1)


def check_threads() -> int:
    asked = os.environ.get("BIOTOPO_CHECK_THREADS", "").strip()
    return max(1, int(asked)) if asked.isdigit() and int(asked) > 0 else max(1, usable() - 1)


@contextmanager
def numba_threads(n: int) -> Iterator[int]:
    """Compiled loops inside use `n` threads, or as many as numba allows; without numba nothing happens."""
    try:
        import numba

        before, now = int(numba.get_num_threads()), max(1, min(int(n), int(numba.config.NUMBA_NUM_THREADS)))
        numba.set_num_threads(now)
    except Exception:                                                # numba is optional
        yield 1
        return
    try:
        yield now
    finally:
        numba.set_num_threads(before)
