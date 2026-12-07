# Changelog

All notable changes to **BIOTOP / BioTopo Studio** (*Stwarzarka / Stwarzanie Organiczne*) are documented in this file.

## [v1.0.0] — Initial Public Release

### Breakthrough Morphogenesis & Physics Engine
- **Dual Conceptual / 3D Print Mode (`design_scope` & `print_structure_mode`):**
  - Clean separation between **Zero-Bias Conceptual Mode** (`design_scope = "conceptual"`, unrestricted physics without printer bed/nozzle clamping) and **DfAM 3D Print / Formwork Mode** (`design_scope = "print_3d"`).
  - Five manufacturing strategies: `auto`, `solid_slicer`, `bionic_infill`, `hollow_shell`, and `formwork_fill`.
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

### Formwork, DfAM & Reality Bridge
- **Formwork & Casting Engine (`formwork.py` & `formwork_materials.py`):**
  - Lost formwork, tear-away V-groove shells, and 2-part ZIP casting molds with pour spouts and air vents.
  - Database of **14 pouring/casting materials** (PU foams, 2K resins, UHPC/concrete, gypsum, silicone), **9 fiber/rebar reinforcements**, hydrostatic pour pressure & exotherm calculator, and Organ-Fabrication bundle export (`organ_recipe_zip`).
- **Reality Bridge & Bionic Splitter:**
  - Physical 3-in-1 calibration coupon generator (`65×28×8 mm` STL) and empirical anisotropic shrinkage/clearance compensation (`reality_bridge.py`).
  - Voxel 3D EDT wall-thickness audit, automatic bed rotation, and Stress-Guided Cut splitting with alignment pins.

### External Interfaces, AI & Licensing
- **API, SDK, CLI & MCP:** FastAPI REST/OpenAPI (`/docs`, `/redoc`), Python SDK (`BiotopoClient`), remote CLI (`biotop_cli.sh`), MCP server (`biotopo-studio`), OpenClaw bidirectional `biotopo.ai_exchange.v1` integration, and FreeCAD / Blender bridges.
- **Dual-License:** Free for noncommercial/academic/educational/hobbyist use under **PolyForm Noncommercial License 1.0.0**; commercial use requires a separate written license via `QuantumIdea.pl` / `QuantumIdea.tech`.
