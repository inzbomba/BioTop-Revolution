## Summary / Podsumowanie
Brief description of what this PR changes and why.

## Scope / Zakres zmian
- [ ] Conceptual Physics / Morphogenesis (`fem.py`, `topo_solver.py`, `genetic.py`, `vascular.py`, `wolff_fields.py`)
- [ ] 3D Print / DfAM / Formwork / Reality Bridge (`bionic_sdf.py`, `formwork.py`, `print3d/`)
- [ ] Web UI / 3D Studio (`biotopo/web/`)
- [ ] API / SDK / CLI / MCP / AI Exchange
- [ ] Documentation / Community / Tests

## Verification Checklist / Lista kontrolna
- [ ] `bionic.design_scope = "conceptual"` remains isolated from `print_3d` printer-bed/nozzle constraints
- [ ] Added or updated automated tests in `tests/`
- [ ] Ran `PYTHONPATH=. .venv/bin/pytest tests/ -v` (or targeted test suites) and verified all pass
- [ ] Ran `node --check` on any modified JS files under `biotopo/web/static/js/`
- [ ] Verified no `workspace/` runtime files (except `workspace/.gitkeep`), `.env` secrets, or hardcoded local home paths are included
- [ ] Verified PL + EN i18n parity for any new Web UI labels
- [ ] Contribution complies with the Dual-License notice in `LICENSE`
