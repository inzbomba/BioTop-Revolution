# Changelog

All notable changes to **BIOTOP / BioTop Studio** (*Stwarzarka / Stwarzanie Organiczne*) are documented in this file.

## [v1.5.1] — 2026-12-23

### Added
- **Connect AI:** one starter prompt with the complete MCP configuration; pasting it into Antigravity, Claude Code or another agent is enough. The **AI Models** window shows Antigravity as connected only after an agent has really used BioTop, and has a button that opens the right dialog.
- **Scale button (✋)** shows or hides the hand / human / bolt silhouette. **Shape / stress** curtain replaces the old bounding-box comparison.
- **Windows:** the program runs as **BioTop Studio** in Task Manager; ending it stops the server, and a second click on the icon shows the running program.
- The release workflow installs, starts, closes, upgrades and uninstalls the Windows package before publishing it.

### Fixed
- **MCP server** started from another folder no longer fails with `No module named 'biotopo'`.
- **Close (⏻)** removes the 3D view and always ends the server within a few seconds, also during a calculation.
- Clipping to the bounding box is the same in both engines; cached stress results are not reused for a moved bounding box.
- Demolding direction in the audit of open-top moulds; mould ZIP download for open-top mode; no false "disconnected" warning for removable and modular moulds.
- Mould parts stay watertight after STL export (very short edges).
- Projects are saved atomically, so a crash or a full disk does not leave a truncated project.
- A warning when the requested voxel size has to be raised.
- The interface wraps correctly at 1366 px, in Polish and English.
- Public demo mode is off by default in Docker, and hides host paths in messages.

## [v1.5.0] — 2026-12-22

### Added & Improved
- **Fast check of the finished body:** new multigrid solver, chosen automatically for larger models (`final_check_solver`: `auto`, `mg`, `amg`, `direct`; `final_check_threads`).
- **Engine 2.0 (optional, `engine: "v2"`):** wider support for solid prints and lower memory use when v2 also computes the mesh.
- **BioTop-Bench:** results record the engine and solver, so rankings never mix them; several attempts per task.
- More English translations of the AI settings.

### Fixed
- The experimental concrete splitter is clearly marked as experimental, is off by default and reports wrong seams with a readable error.

## [v1.4.1] — 2026-12-20

### Removed
- **Smooth NURBS STEP export (`D16`)**: removed `biotopo/bridges/smooth_step_exporter.py` and `tests/test_d16_smooth_step.py`; standard faceted STEP export (`GET /api/download/step_body`) remains. Legacy `?step_mode=smooth_nurbs` requests do not error and return the faceted STEP with `X-Biotopo-Warning: smooth_nurbs removed in 1.4.1`.

### Fixed & Stabilized
- **Public demo compute queue (`P0.1`)**: added `/api/bench/evaluate` to `COMPUTE_QUEUE_PATHS` in `biotopo/web/public_sandbox.py` so concurrent benchmark evaluations are bounded by `BoundedSemaphore` and return `429` when full.
- **Dynamic `NOWOŚĆ` feature badges (`P0.2`)**: synced `BIOTOP_CURRENT_FEATURE_RELEASE` from `/api/health` (major.minor matching) and tagged D14 (`#chkPreviewGrid`) and D15 controls with `data-new-in="1.4.0"`.
- **NumPy `<2.6` pin (`P0.3`)**: pinned `numpy>=1.26,<2.6` in `pyproject.toml` and `requirements.txt` and added `tests/test_skimage_numpy_guard.py` to detect when upstream `scikit-image` fixes its NumPy 2.5 `DeprecationWarning`.
- **Release clean-tree guards (`P0.4`)**: added `git diff --quiet && git diff --cached --quiet` checks to `.github/workflows/release.yml` and `scripts/sync_public_release.sh`.
- **Structured warning logs (`P1.5`)**: replaced silent `except Exception:` blocks in `iterative_agent.py`, `formwork.py`, `freecad_bridge.py`, and `bionic_sdf.py` with `logger.warning(..., exc_info=True)` (and `FreeCAD.Console.PrintWarning` inside generated FreeCAD scripts).
- **`final_check.py` `RuntimeWarning` (`P2.9`)**: moved barycentric `zhit` interpolation inside the existing `np.errstate(divide="ignore", invalid="ignore")` block.
- **Test & state isolation**: cleared global `PIPELINE_CANCEL_EVENT` on start and in `finally` of standalone `_run_stage2_fem` (plus an `autouse` pytest fixture in `tests/conftest.py`); made `biotopo/print3d/profiles.py` respect `BIOTOPO_WORKSPACE_DIR` so local `workspace/printer_profiles.json` calibrations do not leak into tests; switched 7 raw `fetch('/api/` calls in `studio_app.js` to `apiFetch`; updated outdated assertions in `test_d10_coated_skeleton.py` and `spy_eval` (`**kwargs`) in `test_web_ai_audit_fixes.py`.

### Known Issues (tracked for v1.4.2)
- `test_48_stroke_hollow_car_stage3_watertight_and_fast` (pre-existing on `v1.4.0`): synthetic 48-stroke hollow shell car detaches a small second component (2 connected components instead of 1); marked `xfail` without weakening assertions.

## [v1.4.0] — 2026-12-20

### Added & Improved
- **D15 — Orthotropic FDM FEM (Tsai-Wu), Linear Buckling $K_G$ & Goodman Fatigue:**
  - Opt-in 6×6 orthotropic stiffness tensor (`build_orthotropic_D_matrix`), load-linear Tsai-Wu criterion (`sf_tsai_wu = 1/FI >= target`, replacing von Mises in `meets_target` when enabled), linear eigenvalue buckling (`solve_linear_buckling`, Euler-validated < 5%, targets `3.0` thin-walled / `2.0` solid), and Goodman fatigue (`compute_goodman_safety_factor` with composite core masking).
  - Exposed public `voxelize_mesh` alias in `final_check.py`, added optional `Material.ez_ratio` / `Material.fdm_strengths_mpa`, hardened `f_star` / `fdm_strengths_mpa` / `bool` parsing edge cases, and wired REST (`/api/final_check`), MCP (`biotopo_final_check`), and Studio UI controls.
- **D16 — Smooth B-Rep NURBS STEP Export (Opt-In Beta):**
  - Added `biotopo/bridges/smooth_step_exporter.py` with analytic plane/cylinder detection, B-spline surface fitting via FreeCAD/OpenCascade, volume-delta verification (`|ΔV| <= 4%`), and automatic fallback to faceted STEP (`X-Biotopo-Step-Mode` / `X-Biotopo-Warning`).
  - Wired to `GET /api/download/step_body?step_mode=smooth_nurbs`, MCP `biotopo_export_cad`, and Studio UI (keeping `faceted` as default).
- **D14 — Engineering Measurement Grid & Zone Annotations (`Vision Critic Boost`):**
  - Added opt-in `annotate_engineering_grid` on 4-view sheets (`< 300 ms` CPU) with adaptive mm pitch, `A/L/K` zone labels, force arrows, and `HS1..HS3` von Mises hotspots.
  - Enabled by default for multimodal Vision Critic (`iterative_agent.py`) and MCP `biotopo_render_preview`, with an opt-in checkbox (`#chkPreviewGrid`) in Studio UI.
- **D13 — `BioTop-Bench` (25-Task 3D Physics Benchmark for AI Agents):**
  - Deterministic 25-task catalog across 5 categories (`BM`, `BI`, `TC`, `DF`, `BA`), `evaluate_benchmark_submission` / `run_benchmark_suite`, hidden-split seed generator + `validate_seed` / `select_valid_seeds`, and `pass@1` multi-seed interval leaderboard (`biotop-bench-leaderboard/3`).
  - Wired REST `/api/bench/*` and MCP `biotopo_bench_*` tools (bringing MCP 2.0 to **25 annotated tools**), and recalibrated `BA-01` / `BA-02` natively onto `bionic_architecture` (`ENGINE_LIMITED_ARCHETYPES = ()`).
  - Added Phase 4 signing & reproducible harness preparation: `HMAC-SHA256` score signing & provenance stamping (`biotopo/benchmarks/signing.py`, `catalog_sha256`, `engine_version`, opt-in `require_signature` / `require_same_provenance` in `leaderboard.py` & `/api/bench/*`) and `scripts/run_bench_harness.py` (`run`, `select-seeds`, `diag-standard`, `verify`).
- **D17 — Engine 2.0 R&D Prototype (`Sparse Block Grid 8×8×8` SDF & `Matrix-Free` Hex8 PCG):**
  - Isolated opt-in modules `sparse_block_sdf.py` (81–94% RAM reduction on 128³–384³ spheres/brackets) and `matrix_free_fem.py` (element-by-element Hex8 operator matching `FEMProblem` to `~1e-12`).
- **SDF & Architecture Reliability Fixes:**
  - Enforced strict SDF-level `bbox → keep_out → pads` ordering before marching cubes.
  - Passed `allow_degenerate=False` to `marching_cubes` across `bionic_sdf.py`, `bionic_advanced.py`, and `formwork.py` (fixing non-watertight meshes on `BI-04 standard` and `TC-01 high`).
  - Fixed `bionic_architecture` structural/keep-out zone routing (`use_arch_shell`, stopping `keep_out` coercion into `room_cavity`) and accurate `bbox_exceeded` bounds checking against `[-b/2, +b/2]`.

## [v1.3.1] — 2026-12-19

### Added & Improved
- **S1 — Quick Wins & Integration Polish:**
  - Live `fetchState` coalescing wired to SSE version stream; hoisted `syncQuickProviderSelect` / `refreshAiProvidersUI`.
  - True `Twórca ↔ Inżynier Lab` density separation via `.wow-engineer-only` classes on advanced controls.
  - Wired `D8`/`D9` `assembly_manifest` (`keystone`, `insertion_vector`, `assembly_step`, tendon paths) into `#wowAssemblySlider` and `loadSplitParts`.
  - Wired `D12` narrow-band / `wgpu` capsule SDF acceleration into `bionic_sdf.py` (`sdf_accel_backend` telemetry).
  - Opt-in `final_body` verification (`run_final_check`) inside `iterative_agent.py` with `load_path_ok` critic penalty.
- **S2 — Safe Public VPS Sandbox (`BIOTOP_PUBLIC_DEMO=1`):**
  - Added `biotopo/web/public_sandbox.py`: `DemoSessionRegistry` (`workspace/sessions/<uuid>/` with 2 h TTL cleanup), `BoundedSemaphore(2)` compute queue (`429`), ephemeral BYOK header context (`X-BYOK-API-Key`, `X-BYOK-Provider`), and path redaction (`sanitize_public_payload`).
  - Blocked dangerous host endpoints (`/api/server/shutdown`, `POST /api/ai/settings`, `/api/open_freecad`, `/api/open_blender`, `/api/antigravity/launch`) with `403 Forbidden` in public demo mode, plus security headers (`nosniff`, `SAMEORIGIN`, `Referrer-Policy`).
  - Hardened non-root `Dockerfile` (`USER 10001:10001`), `docker-compose.yml` (`no-new-privileges`, `mem_limit`, optional `public-vps` Caddy profile), and `deploy/Caddyfile` (`max_size 25MB`, HSTS, edge blocks).
- **S3 — CAD-Grade Viewport 3D & AI Command Deck:**
  - Unified assistant providers (`antigravity_mcp`, `gemini_cli`) across `app.py` and `param_assistant.py`.
  - Added `POST /api/ai/test_connection`, `#aiConnectionTestResult`, and auto-updating Vision warning banner (`#aiVisionWarnBanner`).
  - Added *Pause & Steer* and *Best-So-Far* loop controls (`pause_check`, `steer_consumer` in `iterative_agent.py`; `/pause`, `/resume`, `/steer`, `/restore_best` endpoints and `#aiJobPanel` UI).
  - Upgraded `Click-on-Mesh` with world-space normal orientation and hover ghost preview; upgraded `morpho_lab.js` gizmos with axis lock (`X/Y/Z`), snap (`Shift`=5 mm, `Alt`=1 mm), and live `Δx, Δy, Δz` HUD.
  - Added 2D Reference Annotation Sketchpad (`openRefAnnotatorModal`), `toggleTensegrityDualPreview`, and dedicated `.ag-toast-err` styling.
- **S4 — MCP 2.0 & Interactive 3D MCP App:**
  - Upgraded `biotopo/mcp_server.py` with `ToolAnnotations` on all 22 tools, 7 `@mcp.resource` primitives (`biotopo://state|metrics|spec|materials|presets|stl` + `ui://biotopo/viewer.html`), 3 `@mcp.prompt` templates (`zero_bias_architect`, `dfam_critic`, `keystone_bridge`), Streamable HTTP transport (`/mcp`), `/health` route, and optional Bearer auth (`BIOTOPO_MCP_TOKEN`).
  - Added self-contained offline WebGL 3D Viewer MCP App (`biotopo/mcp_apps/viewer.html`) with binary/ASCII STL parsing, Solid / RTG Fresnel / Wireframe modes, interactive CT Scan clipping plane (`X/Y/Z` + Auto-Scan), Wolff stress trajectory & hotspot overlay, and app-only `biotopo_viewer_get_mesh` (`visibility: ["app"]`).
  - Added registry/plugin manifests under `integrations/mcp/` (`server.json`, `smithery.yaml`, `README.md`) and `integrations/antigravity/` (`plugin.json`, `mcp_config.json`), and updated `/llms.txt`.

## [v1.3.0] — 2026-12-19

### Added & Improved
- **Portable GPU / iGPU / CPU / VPS Acceleration (`compute_backend.py`, `D12`):**
  - Cross-platform compute profile (`GET /api/system/compute`, `compute` in `/api/health`) classifying discrete GPU, integrated iGPU, and CPU-only VPS hosts with zero hard GPU dependencies.
  - Public VPS safety caps via `BIOTOP_PUBLIC_MODE=1` (`BIOTOP_MAX_WORKERS`, `BIOTOP_MAX_VOXELS`, `BIOTOP_MAX_COATING_CELLS`) and `BIOTOP_COMPUTE_DEVICE=auto|cpu|gpu`.
  - Optional `pyproject.toml` extras: `gpu` (`wgpu`), `cpu-jit` (`numba`), `accel` (`wgpu` + `numba`).
  - Two-level Narrow-Band SDF + Numba parallel CPU fallback (`biotopo/engine/narrow_band_sdf.py`) and portable WGSL/Vulkan compute kernels (`biotopo/engine/gpu_kernels_wgpu.py`) for capsule SDF and `spray_skin` visibility sphere-tracing (RTX 3060 / AMD / Intel iGPU / Apple Silicon).
- **R&D Engine Series (`D7–D10`) Merged & Wired:**
  - **D7 (Turbo-Engine):** vectorized Wolff stress upsampling, AABB streamline slicing, fast NumPy Z-buffer preview rendering, opt-in GA parallelism (`BIOTOP_GA_WORKERS`), and `compute_organic_growth_phase` (`GET /api/morpho/growth_phase`).
  - **D8 (Splitter 2.0):** 5 self-locking interlocking joinery families (`voussoir_wedge`, `osteomorphic_tia`, `condyle_tendon`, `tapered_dovetail`, `branch_bayonet`), `split_trigger` (`bed_overflow` / `intentional_modular`), `joinery_target` (`direct_print` / `segmented_formwork`), `assembly_manifest.json` telemetry, and `mu_static` in `materials.py`.
  - **D9 (Modular Mold):** dedicated `FormworkSettings.mode = "modular_mold"` with undercut-free sectors, core plugs, self-locking keystone collar, tongue-and-groove seals, `GET /api/download/modular_mold_zip`, and `demolding_sequence.json`.
  - **D10 (Coated-Skeleton Fab):** `COATING_MATERIALS` / `COATING_BATHS`, `CoatingSettings`, `FunctionalZone.role = "membrane"`, `POST /api/coating/audit` & `/api/coating/apply`, composite coating FEM (`coating` + `export_deformation_field` in `final_check`), MCP tool `biotopo_coating_audit`, and Studio UI panel (`#coatingFabCard`) with 3-state `ok` (`True` / `False` / `None` unassessed) and `WINDOWS_OFF_AXIS` warning handling.
- **D11 — Multi-Material & FGM `.3mf` Export (`biotopo/print3d/export_3mf.py`):**
  - `GET /api/download/3mf` generates slicer-ready `.3mf` packages for Bambu Studio / OrcaSlicer / PrusaSlicer with FGM infill modifiers (`100%` / `60%`) derived from `.biotop.field.npz` and load/anchor zones, plus optional multi-extruder parts.
- **Tor A1 — Closed `Reality Bridge` Loop & FEM Cache/Warm-Start:**
  - All 5 `reality_calibration` coefficients (`calibrated_wall_offset_mm`, `calibrated_seam_clearance_mm`, `xy_shrinkage_comp_pct`, `measured_strength_factor`, `overhang_limit_deg`) wired strictly in `print_3d` mode across `materials.py`, `bionic_sdf.py`, `analyzer.py`, and Stage 4 splitting.
  - Fixed `_fem_cache_key` (removed cosmetic `bionic_flair`/`trabecular_scale_mm`; added `mesh_quality`, `internal_core_mode`, `design_scope`, `cal_strength`) and added `xphys` warm-start.
- **Tor A2 & WOW Wave 1/2 UI:**
  - Automatic per-release `✨ NOWOŚĆ` / `✨ NEW` badge system (`BIOTOP_CURRENT_FEATURE_RELEASE = '1.3.0'`, `syncNewFeatureBadges`).
  - SSE stream `GET /api/events` with graceful polling fallback and true server-side `cancel_event` inside `TopologyOptimizer.run()`.
  - Editable `#zonesList` with inline editing and 3D *Click-on-Mesh* raycasting, architectural statics creators & geometry audit card (`#archCreatorsCard`), and custom cut-plane inputs in Stage 4.
  - Dual-world visual identity, Fresnel RTG shader, Stencil Cap CT Scan, Before/After curtain, scale silhouette, `Twórca ↔ Lab` toggle, D10 scalar maps (`coating_thickness`/`spray_visibility`/`r_min`), Breathing Deformation (`u_static_mm`/`mode1_disp_norm`), Living Morphogenesis playback, D8/D9 exploded assembly slider, and `.webm` Story Reel recorder.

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
