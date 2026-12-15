# Changelog

All notable changes to **BIOTOP / BioTop Studio** (*Stwarzarka / Stwarzanie Organiczne*) are documented in this file.

## [v1.2.0] — 2026-12-15

### Added & Improved
- **Engineering Final-Body FEM (`final_check`), Real Scale & Environmental Loads:**
  - Real-scale object FEM when `model_scale > 1` (`real_scale`), permanent gravity self-weight (`LoadCase.self_weight`), and full-scale modal mass/frequency calculation (`load_mass_factor`).
  - Selective sliding-bearing support constraints (`FunctionalZone.fixed_dofs`, e.g. `'z'`, `'yz'`, `'xz'`) in static, thermal, and modal FEM, with rigid-body-motion detection and support-conditioning diagnostics (`support_dofs`, `support_warning`).
  - Snow (`loads.snow_kpa`) and windward/leeward shadowed wind (`loads.wind_kpa`, `loads.wind_dir_deg`, `wind+`/`wind-` cases, `LoadCase.wind_factor`) surface loads in real object scale (`climate_loads`).
  - Short-, dynamic-, and long-term elastic moduli (`e_mode = "short" | "dyn" | "long"`, `Material.E_dyn_mpa`, `Material.E_long_mpa`) across concrete, 3DCP, geopolymer, and GL24h timber materials.
  - Thermal pre-strain (`temperature_uniform_k`, `alpha_per_k`) and multi-load-case governing envelope (`load_cases`) wired through REST API (`/api/final_check`), MCP (`biotopo_final_check`), and Studio UI.
- **Architectural Statics Creators, Primitives & Geometry Audit:**
  - Dedicated parametric creators: arch/bridge statics (`arch_statics`), funicular shell form-finding (`shell_formfinding`), and 3D force-equilibrium arboreal supports (`tree_statics`).
  - Standalone curved `shell` and `wall` stroke primitives, exact `flat_top` passing-trunk preservation, exact `polygon` `keep_out` CAD booleans, targeted `cutout` `applies_to`, and BESO plate stress-map fenestrations (`GET/POST /api/plate_stress_map`).
  - Independent geometry continuity & merged-stroke contact audit (`geometry_audit.py` / `POST /api/audit/geometry`) and non-overwriting project save defaults (`overwrite=False`).
- **Composite Skin+Core FEM & Mass:**
  - Voigt-bounded Hashin-Shtrikman effective modulus for composite cores.
  - True two-material Hex8 voxel FEM in `final_check` (distinguishing outer skin from enclosed cavity pockets, with pure-skin fallback for `monolithic_solid` or zero-cavity geometry).
  - Accurate combined `skin + cavity` composite mass calculation in `analyzer.py`; non-foam cores are no longer coerced into `structural_foam`.
- **Formwork & Materials:**
  - Single-piece open-top casting mold mode (`FormworkSettings.mode = "open_top"`).
  - Demolding undercut area and angle audit report, plus air vents placed across all local ceiling peaks.
  - Rheology-aware automatic widening of pour and vent ports (`auto_adjust_ports_for_flow`).
  - Added structural casting `gypsum` material and updated `concrete.min_feature_mm` to `15.0 mm`.
- **Architectural, Scale-Model & Print Prep:**
  - Scale-model mode (`scale_model_mode`) with automatic nozzle-safe thickening and a 1:1 full-scale dimensions report.
  - Exact flat-top `plate` roofs (`flat_top`) free of capsule waviness and rib blend bulge, plus distributed `surface_pressure_kpa`, `add_solid_boss=False`, and `clip_to_bounding_box`.
  - Top-down plate Von Mises stress map (`GET/POST /api/plate_stress_map`) and stress-driven skylight fenestrations (`fenestration_max_area_pct`, `fenestration_stress_threshold_mpa`).
  - Sampled curve/node export (`GET /api/download/skeleton_json`) and `1920×1080+` transparent single-view preview renders (`POST /api/preview_render`).
  - 3D force-equilibrium arboreal support generator (`tree_statics` / `POST /api/architectural/tree_support`).
  - Multi-criteria print orientation scoring (stability/tipping risk, bed contact area, `-Z` roof-down preference, and support mark placement) plus user-defined cut planes (`custom_cut_axis`, `custom_cut_offset_mm`, `custom_cut_points`) and `auto_lay_flat` with dowel pins.
- **Solver, Optimizer & Diagnostics:**
  - Tight active domain bounds for `plate` and `box` elements and validator warning for thin curves (`< 1.5×` voxel size).
  - User-respected `smoothing_iterations` with thin-curve Taubin compensation and `stroke_radius_audit`, removal of the 2.8% floor on `organic_blend_radius`, exact `preserve_exact_thickness` for `solid_body` zones, and exact `flat_base_cut` with offset reporting.
  - Mirror symmetry filtering (`optimizer.symmetry`), design vs. total achieved `volume_fraction` readout, `stress_constraint_active` flag, reliability warning for thin members (`< 3` FEM elements), and accurate `self_weight_mass_kg` computed from high-resolution SDF volume.
- **AI Director, Web API, UI & Release Tooling:**
  - `compute_spec_diff` structural diffs for `strokes` and `zones`, removal of unrequested `strategy_weights` injection, and full flat & nested `manual_overrides` support with `strict=true` (HTTP 422) in `POST /api/ai/refine_model`.
  - `POST /api/preview_render` JSON body support with unknown-key `warnings`.
  - English localization for the left panel and activity log, `412px` mobile layout/overflow fix, wall perimeters readout fix (`manufacturingCtrl.getWallPerimeters()`), FreeCAD availability indicator in the STEP export menu, dead `#assist*` JS/CSS cleanup, gypsum & GL24h PBR render profiles, and safe boundary-anchored version bump & release tag automation.

## [v1.1.1] — 2026-12-12

### UI & Workflow
- Studio UI cleanup (index.html, CSS, studio_app.js), reworked Prompt Director, manufacturing panel additions, expanded formwork materials, and composite FEM / bionic SDF fixes.

### Removed
- Removed the legacy `#assistCard` Parameter Assistant UI card and `NOWOŚĆ` badges from the Studio UI (consolidated into **MorfoPilot AI** / Prompt Director; the `/api/ai/assistant/*` API endpoints remain available).

## [v1.1.0] — 2026-12-10

### Engineering Verification & CAD Export
- **Final-Body Voxel Hex8 FEM Verification:** Added post-generation voxel Hex8 FEM check (`POST /api/final_check`, CLI `final-check`, MCP `biotopo_final_check`) with UI button, auto-check toggle, multi-load-case single factorization, and automatic voxel coarsening for large parts.
- **Whole-Body Faceted STEP Export:** Added `/api/download/step_body` for exporting the complete finished solid body alongside interface-only STEP zones.

### AI Reliability & Import Upgrades
- **Model-Aware Timeouts & Honest Fallback:** Per-model/effort AI timeout floors, explicit `ai_fallback` flag with red UI banner, tolerant chat-JSON import, and improved offline parameter synthesis.

### Installers, Packaging & Public Releases
- **Windows Installer Reliability Fixes:** Fixed PowerShell 5.1 `Buffer.BlockCopy` crash in `Get-DepsHash` (`MemoryStream` rewrite), added `ensurepip` fallback, unbuffered real-time `pip` progress streaming, `UseMnemonic = $false`, `installer.log`, and safe GUI exception handling.
- **Terminal Installer Option (`install_windows_cli.bat`):** Added a dedicated terminal-mode launcher alongside `install_windows.bat` (GUI).
- **Clearer GitHub Releases & Download UX:** Top-level OS download/install matrix in `README.md` / `README_PL.md` and release notes template in `.github/workflows/release.yml`.

## [v1.0.0] — Initial Public Release

### Breakthrough Morphogenesis & Physics Engine
- **Dual Conceptual / 3D Print Mode (`design_scope` & `print_structure_mode`):**
  - Clean separation between **Zero-Bias Conceptual Mode** (`design_scope = "conceptual"`, unrestricted physics without printer bed/nozzle clamping) and **DfAM 3D Print / Formwork Mode** (`design_scope = "print_3d"`).
  - Five manufacturing strategies: `auto`, `solid_slicer`, `bionic_infill`, `hollow_shell`, and `formwork_fill`.
- **9 Internal Core Architectures (`internal_core_mode`) & Project Soul:**
  - Dedicated interior synthesis across 9 bio-inspired structures (`trabecular_bone`, `tpms_minimal`, `cellular_spinodoid`, `avian_pneumatic`, `hollow_shell`, `micro_truss`, `fgm_field`, `fractal_vascular`, `monolithic_solid`), paired with **Core Efficiency (Bone Index)**, **Technology Gap** notices, **🦴 X-Ray (RTG)**, and animated **🔬 CT Scan** interior inspection.
- **Hex8 FEM + Asymmetric Tension/Compression & Buckling/Modal Awareness:**
  - Stress-constrained 3D Hex8 topology optimization with asymmetric compressive strength ratio, first eigenfrequency (`first_eigenfreq_hz`), and buckling load factor estimation.
- **SGLD + Memetic Genetic Algorithm / Pareto / MAP-Elites:**
  - Exploratory perturbation mechanisms (**SGLD** with **Cosine Annealing**, **Spatial Dropout**, and reproducible **Seed**) to escape local minima.
  - Evolutionary **Memetic GA** search (`run_genetic_topology_evolution`, `breed_variants`) producing non-obvious Pareto-optimal topologies and **MAP-Elites** behavioral diversity archives.
- **Murray's Law Vascular Channels (`build_murray_vascular_sdf`):**
  - Hierarchical branching fluid/structural vascular channels synthesized directly inside the SDF field according to Murray's branching law.

### 3D Visualization, Telemetry & Showcase Studio
- **Wolff 3D Principal Stress Streamlines (`trace_wolff_streamlines`):**
  - Real-time 3D tension (amber) and compression (cyan) principal stress lines with animated flow pulses in the WebGL viewport (`morpho_lab.js`) and JSON export (`biotop_wolff_paths.json`).
- **Morphogenesis Growth Timeline & Volumetric Field Export:**
  - Frame-by-frame optimization timeline (`growth_frames` / `serialize_growth_frames_json`) plus `.biotop.field.npz` volumetric tensor field export (`xphys_3d`, `vm_3d`, `principal_dirs_3d`, `principal_sigmas_3d`).
- **Bioluminescent Studio UI, Cinema Showcase Mode & 1-Click WebM Recorder:**
  - 3-point ACES Filmic studio lighting, HUD overlay (`Tryb Kino`), and automated 360° turntable recording (`biotop_showcase.webm`) directly in the browser.
- **Lightweight 3D Render Studio (`render_studio.js`):**
  - Procedural Z-up Studio IBL (`PMREMGenerator`), `PCFSoftShadowMap` real-time soft shadows on a scale-adaptive shadow-catcher ground plane, 15 material-aware `MeshPhysicalMaterial` PBR profiles, 4 curated lighting presets (`BioLab`, `Studio`, `Clay`, `Dramatic`), smooth camera transitions, and 1-click **Studio PNG** snapshot export.

### Formwork, DfAM & Reality Bridge
- **Formwork & Casting Engine (`formwork.py` & `formwork_materials.py`):**
  - Lost formwork, tear-away V-groove shells, and 2-part ZIP casting molds with pour spouts and air vents.
  - Database of **14 pouring/casting materials** (PU foams, 2K resins, UHPC/concrete, gypsum, silicone), **9 fiber/rebar reinforcements**, hydrostatic pour pressure & exotherm calculator, and Organ-Fabrication bundle export (`organ_recipe_zip`).
- **Reality Bridge & Bionic Splitter:**
  - Physical 3-in-1 calibration coupon generator (`65×28×8 mm` STL) and empirical anisotropic shrinkage/clearance compensation (`reality_bridge.py`).
  - Voxel 3D EDT wall-thickness audit, automatic bed rotation, and Stress-Guided Cut splitting with alignment pins.

### External Interfaces, AI & Licensing
- **API, SDK, CLI & MCP:** FastAPI REST/OpenAPI (`/docs`, `/redoc`), Python SDK (`BiotopoClient`), remote CLI (`biotop_cli.sh`), MCP server (`biotopo-studio`), OpenClaw bidirectional `biotopo.ai_exchange.v1` integration, and FreeCAD / Blender bridges.
- **Cross-Platform 1-Step Launcher & Auto Hardware Profile:** Unified local offline bootstrapper (`start.py`, `start_windows.bat`, `start_mac_linux.sh`, Docker Compose) with automatic `auto` RAM/CPU hardware profile detection and bilingual `PL | EN` Web UI.
- **Dual-License:** Free for noncommercial/academic/educational/hobbyist use under **PolyForm Noncommercial License 1.0.0**; commercial use requires a separate written license via `QuantumIdea.pl` / `QuantumIdea.tech`.
