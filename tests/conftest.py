"""Global pytest fixtures & workspace isolation so tests never mutate tracked `workspace/` files."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

_EARLY_TMP_WS: tempfile.TemporaryDirectory[str] | None = None


def pytest_configure(config: pytest.Config) -> None:
    """Redirect `BIOTOPO_WORKSPACE_DIR` before test modules import `biotopo.web.app`."""
    global _EARLY_TMP_WS
    if _EARLY_TMP_WS is None:
        _EARLY_TMP_WS = tempfile.TemporaryDirectory(prefix="biotopo_pytest_early_")
        os.environ["BIOTOPO_WORKSPACE_DIR"] = _EARLY_TMP_WS.name
    # Hundreds of tests build a form from words; without this each would also run the check of the finished body.
    # tests/test_v16_check_choice.py removes it and tests the real default.
    os.environ.setdefault("BIOTOPO_FINAL_CHECK", "off")


def pytest_unconfigure(config: pytest.Config) -> None:
    global _EARLY_TMP_WS
    if _EARLY_TMP_WS is not None:
        _EARLY_TMP_WS.cleanup()
        _EARLY_TMP_WS = None


@pytest.fixture(scope="session", autouse=True)
def isolated_biotopo_workspace(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Ensure all web app outputs, renders, references, projects, and AI inbox stay inside pytest tmp_path."""
    import biotopo.web.app as app_mod

    ws = tmp_path_factory.mktemp("biotopo_workspace")
    prev_env = os.environ.get("BIOTOPO_WORKSPACE_DIR")
    os.environ["BIOTOPO_WORKSPACE_DIR"] = str(ws)
    app_mod.configure_workspace(ws, reset_ai_inbox=True)
    try:
        yield ws
    finally:
        app_mod.reset_state(run_pipeline=False)
        if prev_env is None:
            os.environ.pop("BIOTOPO_WORKSPACE_DIR", None)
        else:
            os.environ["BIOTOPO_WORKSPACE_DIR"] = prev_env


@pytest.fixture(scope="module", autouse=True)
def reset_studio_between_modules(isolated_biotopo_workspace: Path) -> Iterator[None]:
    """Reset in-memory studio STATE and AI job queue cleanly between test modules."""
    import biotopo.web.app as app_mod

    app_mod.reset_state(run_pipeline=False)
    yield
    app_mod.reset_state(run_pipeline=False)


@pytest.fixture(autouse=True)
def reset_global_cancel_event() -> Iterator[None]:
    """Ensure the global cancel events never leak across tests."""
    import biotopo.web.app as app_mod

    events = [getattr(app_mod, n) for n in ("PIPELINE_CANCEL_EVENT", "SKETCH_CANCEL_EVENT") if hasattr(app_mod, n)]
    for e in events:
        e.clear()
    try:
        yield
    finally:
        for e in events:
            e.clear()
