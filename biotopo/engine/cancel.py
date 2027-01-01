"""Cancelling a long computation from another thread without passing an event through every function.

`with cancel_scope(event): ...` around the work; loops call `check_cancelled()`, which raises `ComputationCancelled`
once the event is set. Without a scope the check costs one lookup and does nothing.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator, Optional

_EVENT: ContextVar[Optional[Any]] = ContextVar("biotopo_cancel_event", default=None)
_LISTENER: ContextVar[Optional[Callable[[str, str], None]]] = ContextVar("biotopo_progress_listener", default=None)
_DEADLINE: ContextVar[Optional[float]] = ContextVar("biotopo_deadline", default=None)
_PARTIAL: ContextVar[Optional[Callable[[Any], None]]] = ContextVar("biotopo_partial_listener", default=None)


class ComputationCancelled(RuntimeError):
    """The user cancelled the computation."""


class OutOfTime(RuntimeError):
    """The step used up the time it was given (see `time_limit`)."""


@contextmanager
def time_limit(seconds: float) -> Iterator[None]:
    """Work inside stops with `OutOfTime` at the next `check_cancelled()` after `seconds`; an outer limit stays in force."""
    end, outer = time.monotonic() + seconds, _DEADLINE.get()
    before = _DEADLINE.set(end if outer is None else min(end, outer))
    try:
        yield
    finally:
        _DEADLINE.reset(before)


@contextmanager
def progress_scope(listener: Optional[Callable[[str, str], None]]) -> Iterator[None]:
    """`listener(pl, en)` hears what a long computation is doing now (see `report_progress`)."""
    before = _LISTENER.set(listener)
    try:
        yield
    finally:
        _LISTENER.reset(before)


def report_progress(pl: str, en: str) -> None:
    check_cancelled()
    listener = _LISTENER.get()
    if listener is not None:
        try:
            listener(pl, en)
        except Exception:                                            # a message that cannot be shown is no reason to stop counting
            logging.getLogger(__name__).warning("Progress was not reported", exc_info=True)


@contextmanager
def partial_scope(listener: Optional[Callable[[Any], None]]) -> Iterator[None]:
    """`listener(data)` gets results that are ready while the rest is still being computed (see `publish_partial`)."""
    before = _PARTIAL.set(listener)
    try:
        yield
    finally:
        _PARTIAL.reset(before)


def publish_partial(data: Any) -> None:
    listener = _PARTIAL.get()
    if listener is not None:
        try:
            listener(data)
        except Exception:
            logging.getLogger(__name__).warning("Partial results were not published", exc_info=True)


@contextmanager
def cancel_scope(event: Optional[Any]) -> Iterator[None]:
    before = _EVENT.set(event)
    try:
        yield
    finally:
        _EVENT.reset(before)


def is_cancelled() -> bool:
    """A computation that can end with what is ready asks this. When nobody wants even that (`event.abandoned`), it ends here."""
    event = _EVENT.get()
    stopped = event is not None and event.is_set()
    if stopped and getattr(event, "abandoned", False):
        raise ComputationCancelled("Obliczenia zostały porzucone, bo bryła się zmienia.")
    return stopped


def check_cancelled() -> None:
    event = _EVENT.get()
    if event is not None and event.is_set():
        raise ComputationCancelled("Obliczenia zostały anulowane przez użytkownika.")
    end = _DEADLINE.get()
    if end is not None and time.monotonic() > end:
        raise OutOfTime("The time given to this step is over.")
