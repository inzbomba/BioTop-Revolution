---
name: Bug Report
about: Report a bug in BIOTOP / BioTopo Studio (solver, DfAM, Web UI, API, or MCP)
title: "[Bug]: "
labels: bug
assignees: ''
---

## Describe the Bug / Opis błędu
A clear and concise description of what went wrong.

## Design Scope & Mode / Tryb projektowy
- `design_scope`: `conceptual` / `print_3d`
- `print_structure_mode`: `auto` / `solid_slicer` / `bionic_infill` / `hollow_shell` / `formwork_fill`
- Preset or custom `BionicSpec` summary:

## Steps to Reproduce / Kroki reprodukcji
1. Start Studio (`python3 start.py`, `start_windows.bat`, `./start_mac_linux.sh`, `./run_studio.sh`, or `BiotopoClient`)
2. Load preset / configure parameters:
3. Run stage (`1` / `2` / `3` / `4`):
4. Observed error or unexpected output:

## Expected Behavior / Oczekiwane zachowanie
What you expected to happen.

## Environment / Środowisko
- OS: (e.g. Ubuntu 24.04)
- Python version: (e.g. Python 3.12 via `.venv`)
- Browser (if Web UI): (e.g. Chrome / Firefox)
- Relevant test command output (`PYTHONPATH=. .venv/bin/pytest ...`) or sanitized logs (please remove any API keys or local user paths).
