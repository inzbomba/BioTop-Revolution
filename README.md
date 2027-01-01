# BIOTOP — BioTop Studio (Organic Creation / Creating Instead of 3D Printing)

![BIOTOP Hero Showcase](docs/showcase/03_biotop_hero_banner.png)

> 🌐 **Language / Język:** 🇬🇧 English (below) · 🇵🇱 **[Polski (`README_PL.md`)](README_PL.md)**
>
> **`v1.8.0`** | **`Python 3.10+`** | **`FFT RVE + Hex8 FEM · Tsai-Wu · Buckling · BioTop-Bench`** | **`wgpu/Numba · 37-Tool MCP 2.0 + 3D App`** | **Dual-License: [`PolyForm NC 1.0.0 / Commercial`](LICENSE)**
>
> 🌐 **[QuantumIdea.pl](https://quantumidea.pl)** · **[QuantumIdea.tech](https://quantumidea.tech)** · ✨ **[Project Soul](docs/PROJECT_SOUL_EN.md)** · 📋 **[Changelog](CHANGELOG.md)** · 🤝 **[Contributing](CONTRIBUTING.md)** · 🔒 **[Security](SECURITY.md)**

Bionic 3D engineering environment combining dual-scale **Hex8 FEM** topology optimization, stress-driven **SKO** morphogenesis, **Formwork** casting/mold synthesis, **DfAM** 3D-print preparation, a bioluminescent 3D Web UI (with automatic `PL | EN` localization), multi-agent AI support, and a full suite of external interfaces (**HTTP REST/OpenAPI**, **Python SDK**, **Remote CLI**, **MCP**).

---

## 🌱 New in 1.7: the Atlas

![The Atlas, first screen](docs/showcase/07_atlas_start.jpg)

1. **Write what you need**, for example "a roof over two cars, with snow". The AI proposes the forces and you approve them.
2. **Look at the body and change it in words**: "a lighter back", "thicker rear legs".
3. **Press "Calculate"**: the program checks the finished body and says "Holds", "Does not hold" or "Undecided", with the reason.
4. **Take it to print**: STL, 3MF and a division into parts that interlock.

**No keys and no API fees:** choose "Ordinary chat", copy the command to ChatGPT, Gemini, Grok or Claude and paste the answer. **Studio** has every setting in the same style; the former screen stays as "Classic view" in the menu.

| Hall 20 × 40 m | Studio |
| :---: | :---: |
| ![Hall in the Atlas](docs/showcase/08_atlas_hall.jpg) | ![Studio in the Atlas](docs/showcase/09_atlas_studio.jpg) |

> The check computes one bonded body of one material; it is not a building design. Large buildings are heavier than they need to be for now: the grid cannot show thin cladding yet.

---

## ⬇️ Download & Install (Latest Release)

👉 **[Download Latest Release (`v1.8.0`)](https://github.com/inzbomba/BioTop-Revolution/releases/latest)**

Prefer the former program? **BioTop Classic 1.5.x** stays available: [release v1.5.1](https://github.com/inzbomba/BioTop-Revolution/releases/tag/v1.5.1), branch [`classic-1.5`](https://github.com/inzbomba/BioTop-Revolution/tree/classic-1.5). Its strength check is less strict than the one in 1.8.

> **Tip — Not sure which file to pick?** Ignore `Source code (zip/tar.gz)` at the bottom of Releases — download the single installer for your OS from the table below:

| System | What to download (from Releases) | How to install (1 step) | Daily launch |
| :--- | :--- | :--- | :--- |
| **Windows** | `BioTopStudio-Setup-1.8.0.exe` *(recommended 1-click installer)* | Double-click the `.exe` and follow the wizard (auto-installs Python 3.12 + `.venv` + Desktop shortcut). *From ZIP/source:* double-click `install_windows.bat` (GUI) or `install_windows_cli.bat` (terminal). | Desktop / Start Menu shortcut **BioTop Studio** or `start_windows.bat` |
| **macOS** | `BioTopStudio-1.8.0-macos.dmg` | Open `.dmg`, drag **BioTop Studio.app** to **Applications**, and launch. *From source:* `./install_mac_linux.sh`. | **BioTop Studio.app** or `./start_mac_linux.sh` |
| **Linux** | `biotop-studio_1.8.0_all.deb` *(Ubuntu/Debian)* or `BioTopStudio-1.8.0-linux.tar.gz` | `.deb`: `sudo apt install ./biotop-studio_*.deb` · `.tar.gz`: extract and run `./install_mac_linux.sh`. | App Menu **BioTop Studio** or `./start_mac_linux.sh` |

---

## Showcase — Morphogenesis & 3D Wolff Stress Streamlines

| SGLD Morphogenesis + Wolff's Law (Growth Timeline) | 360° Turntable & 3D Wolff Stress Streamlines |
| :---: | :---: |
| ![BIOTOP Morphogenesis Growth](docs/showcase/01_morphogenesis_growth.gif) | ![BIOTOP Wolff Streamlines Turntable](docs/showcase/02_wolff_turntable.gif) |
| *Iterative load-bearing evolution with captured `growth_frames`* | *Principal tension (amber) and compression (cyan) trajectories on bionic geometry* |

> **🎬 3D Render Studio (*Living Morphogenesis*), Cinema Mode & Story Reel `.webm`:** The built-in 3D viewport features **3D Render Studio** (procedural Z-up IBL, real-time soft shadows `☀️ Shadows`, 15 material-aware PBR profiles, 4 lighting presets: `BioLab`, `Studio`, `Clay`, `Dramatic`, bioluminescent **🦴 Fresnel X-Ray** shader, animated **🔬 CT Scan with filled *Stencil Cap* cross-section**, **Living Morphogenesis** growth playback, **Breathing Deformation** from static deflection & 1st eigenmode, **Before / After 3D** comparison curtain, **Click-on-Mesh** editing, **Cinema Mode** telemetry HUD, 1-click **📸 Studio PNG** snapshot export, and **1-Click Story Reel `.webm`** recording in `16:9`, `9:16`, and `1:1`; curated showcase assets live in [`docs/showcase/`](docs/showcase/)).

---

## Why BIOTOP? (Unique Strengths vs. Text-to-3D & Traditional CAD)

| Dimension | Text-to-3D AI Generators (e.g. Meshy / Tripo) | Traditional CAD / CAE | **BIOTOP — BioTop Studio (`v1.8.0`)** |
| :--- | :--- | :--- | :--- |
| **Geometry Foundation** | Aesthetic hollow shells with zero structural physics | Manual blocks/fillets or costly lattice add-ons | **First-Principles Physics:** dual-scale **FFT RVE + Hex8 FEM** + full-scale **`final_check` 1:1** (wind, snow, thermal, modal Hz, skin+core) |
| **Interfaces & Watertightness** | Non-manifold meshes lacking functional tolerances | Exact B-Rep, rigid organic workflows | **SDF + `manifold3d` B-Rep Hybrid:** organic lattices + deterministic bolt holes, sockets, and flat base (`is_watertight`) |
| **Beyond Standard Printing** | No DfAM wall audit or interlocking joints | Requires separate tooling & plugins | **`Splitter 2.0`** (parts that interlock like bones: every branch cut and joined on its own, joints picked for the place, cuts guided by stress, assembly checked for collisions in software), **`modular_mold`** (undercut-free sectors), **`Coated-Skeleton Fab`** (electroplating, dip membranes, spray), and **FGM `.3mf`** |
| **Physical Feedback Loop** | No material/printer calibration loop | Manual tolerance spreadsheets | **Closed `Reality Bridge`:** `65×28×8 mm` coupon → 5 calibration coefficients (shrinkage, clearance, wall offset, strength, overhang) |
| **Privacy & AI Agents** | Cloud-only / no physics verification | Expensive enterprise seats | **100% offline** (1-click installers + `wgpu`/Numba, VPS demo `BIOTOP_PUBLIC_DEMO=1` — shared visitor state/projects), **25-tool MCP 2.0 + 3D WebGL App**, and **`BioTop-Bench` (25 tasks)** |

---

## Breakthrough Pillars (*Organic Creation* — `v1.8.0`)

1. **Zero-Bias Conceptual Mode, 9 Internal Cores (`internal_core_mode`) & Dual-Scale Physics (FFT RVE + `final_check` 1:1):**
   - Strict separation between pure physical optimization (`conceptual` — zero printer-bed or nozzle constraints) and hard DfAM auditing (`print_3d`), with **9 internal core architectures** (`trabecular_bone`, `tpms_minimal`, `cellular_spinodoid`, `avian_pneumatic`, `hollow_shell`, `micro_truss`, `fgm_field`, `fractal_vascular`, `monolithic_solid`), **Bone Index**, **FFT RVE homogenization** ($6\times6$ `C_eff`), tension/compression asymmetry, and full-scale **two-material Hex8 `final_check`** (climate loads, thermal pre-strain, modal Hz, **orthotropic FDM Tsai-Wu**, **linear buckling $K_G$**, **Goodman fatigue**, composite skin+core/coating).
2. **SGLD + Memetic Genetic Algorithm (`GA`) / Pareto / MAP-Elites:**
   - Escapes local minima using exploratory **SGLD** perturbations (**Cosine Annealing**, **Spatial Dropout**, reproducible **Seed**) and evolves diverse solution families across a Pareto front and MAP-Elites archive.
3. **3D Wolff Stress Streamlines, Living Morphogenesis & Murray Vascular Channels:**
   - Traces 3D principal stress trajectories (`trace_wolff_streamlines`) with animated WebGL pulses, organic growth phase playback (`compute_organic_growth_phase`), **Fresnel X-Ray**, **Stencil Cap CT Scan**, **Breathing Deformation**, **Story Reel `.webm`**, `.biotop.field.npz` tensor export, and hierarchical Murray-law internal channels (`build_murray_vascular_sdf`).
4. **Splitter 2.0 (`Interlocking`), `modular_mold`, `Coated-Skeleton Fab`, FGM `.3mf` & `Reality Bridge`:**
   - **`Splitter 2.0` (`interlocking.py`):** big models become parts that fit together the way nature joins them: a bone-like condyle with a tendon duct (`condyle_tendon`), arch wedges locked by a *Keystone* (`voussoir_wedge`), osteomorphic blocks (`osteomorphic_tia`), a tapered dovetail (`tapered_dovetail`) and a twist lock for branches (`branch_bayonet`), plus wave, suture and scarf seams. The same forces that grew the shape guide the split: depending on the style, they move the cut away from stress peaks or set the angle of the joint. For the interlocking joints the program checks that the parts slide together without collisions and writes the assembly order (`assembly_manifest.json`). Print a small sample first to set the clearance for your printer.
   - **Formwork & `modular_mold`:** lost, peel-away, `open_top`, 2-part ZIP, and **undercut-free multi-sector `modular_mold`** casting molds with calculators for **14 pourable fills** and **9 reinforcements**.
   - **`Coated-Skeleton Fab`:** physics auditors and composite FEM for **electroplating Cu/Ni/Cr** (Faraday shielding), **capillary dip-coating** (*dragonfly-wing* `dip_membrane_bridge`), and **spray-coating (`spray_skin`)**.
   - **FGM `.3mf` & Closed `Reality Bridge`:** slicer-ready multi-material `.3mf` packages with infill modifiers for Bambu Studio / OrcaSlicer / PrusaSlicer and all 5 `reality_calibration` coefficients wired across `print_3d`.
5. **Architecture, Interactive 3D Studio, `BioTop-Bench` & 37-Tool MCP 2.0 Server:**
   - Architectural statics creators (`arch_statics`, `shell_formfinding`, `tree_statics`), exact `flat_top` plates, top-down `plate_stress_map` skylights, `scale_model_mode`, **Click-on-Mesh 3D** zone editing, **Pause & Steer AI Deck**, **Public VPS Sandbox (`BIOTOP_PUBLIC_DEMO=1` — note: visitors share projects and outputs)**, **Engineering Grid Vision Critic**, **`BioTop-Bench` (25-task deterministic 3D physics benchmark for AI agents)**, **SSE (`/api/events`)** live updates with server-side `cancel_event`, portable **`wgpu` + `numba` + Narrow-Band SDF** acceleration (isolated `Sparse Block SDF` / `Matrix-Free Hex8` R&D prototype, not wired), and a **25-tool MCP 2.0 server** (Streamable HTTP `/mcp`, Resources, Prompts, and offline **WebGL 3D Viewer MCP App**).

---

## Design Paradigm (First Principles — Zero-Bias) & Project Soul

> **Guiding Motto:** **Prelude to future technologies (zero manufacturing constraints)** — full manifesto: [`docs/PROJECT_SOUL_EN.md`](docs/PROJECT_SOUL_EN.md) ([PL: `docs/DUSZA_PROJEKTU.md`](docs/DUSZA_PROJEKTU.md))

BioTop Studio is built around a paradigm shift in engineering and manufacturing: instead of following traditional CAD habits (orthogonal blocks, unnecessary monoliths, symmetry out of habit), we design from **first principles of physics** for exact loads and boundary conditions (**Zero-Bias**). **Nature** serves as the benchmark that breaks conventional mental patterns — so instead of wasteful solid blocks we prioritize **internal architectures** (trabecular bone, avian septa, TPMS surfaces), optional **hollow shells/tubes** (material placed strictly on the skin — e.g., future wave- or field-forming technologies), or a deliberate **monolithic solid** (concrete, rebar, metal — without worrying about formwork during conceptual exploration). A separate **3D Print / Formwork Mode** then bridges the geometry to today's manufacturing reality.

---

## Conceptual Genesis — QuantumIdea.pl & QuantumIdea.tech (From 3D Printing to Creating)

The **BIOTOP / BioTop Studio** vision (**Stwarzarka / Organic Creation**) grows directly out of essays published on **[QuantumIdea.pl](https://quantumidea.pl)** and **[QuantumIdea.tech](https://quantumidea.tech)** — moving beyond manual CAD meshes and conventional 3D printing toward autonomous **creation** driven by function, physics, and natural laws:

- 📜 [**"Ewolucja druku 3D: Stwarzarka — kolejny poziom abstrakcji procesu produkcji"** (QuantumIdea.pl, 2020, PL)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) — manifesto for moving from manual solid modeling to a higher abstraction layer of manufacturing (*Stwarzarka*).
- 🌱 [**"Dlaczego zacząłem?" — Natural Topology** (QuantumIdea.pl, 2020, PL)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) — genesis of exploring natural topology and structures inspired by living organisms.
- 🚀 [**"Creating Instead of 3D Printing"** (QuantumIdea.tech, EN)](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/) — expansion of first-principles physical design, bionics, and intelligent synthesis rather than merely printing pre-drawn shapes.

---

## Conceptual Mode vs 3D Print / Formwork (`design_scope` & `print_structure_mode`)

BioTop Studio separates unconstrained physical optimization from additive manufacturing rules via `bionic.design_scope` and `bionic.print_structure_mode`:

- **`bionic.design_scope = "conceptual"` (Conceptual Mode — Prelude to future technologies):**
  - **Zero manufacturing constraints:** ignores printer bed limits (`printer_bed_mm`), nozzle diameter (`nozzle_mm`), overhang angles, CNC tooling, casting drafts, or formwork.
  - Defaults to internal architectures (bone-like trabeculae, TPMS, avian septa, or continuous FGM gradients) or pure hollow shells/tubes (material strictly on the surface). Even when designing a solid monolith (concrete, reinforced concrete, metal), manufacturing barriers remain ignored — **we do not constrain physics by how to build a mold**.
- **`bionic.design_scope = "print_3d"` (3D Print / Formwork Mode — Today's Production Reality):**
  - **The only mode** enforcing real-world manufacturing limits: DfAM audit for the selected `printer_profile`, `printer_bed_mm`, `nozzle_mm` (3D EDT voxel wall-thickness measurement), overhang checks, and automatic bionic multi-part splitting in Stage 4.
  - Geometry strategy controlled by **`bionic.print_structure_mode`**:
    - `auto` — automatically selects the optimal strategy from `BionicSpec`,
    - `solid_slicer` — smooth, watertight outer STL intended for slicer infill,
    - `bionic_infill` — explicit openwork / bionic lattice geometry inside the STL (with optional outer skin `enclosed_infill_shell`),
    - `hollow_shell` — thin-walled hollow shell with target wall thickness (and optional SLA/SLS drain holes),
    - `formwork_fill` — printable lost, peel-away, or 2-part casting mold with pour sprue and air vents for PU foam, resin, adhesive, or concrete/UHPC.

---

## Quick Start (Linux / macOS / Windows / Docker)

**100% local & free out of the box:** the FEM solver, 3D bionic generator, DfAM audit, Formwork, Reality Bridge, and 3D Web UI run completely offline without cloud AI API keys (cloud keys are optional). The **`auto`** hardware profile automatically scales solver workloads to your machine's RAM and CPU.

### 1. Launch Web UI (1 Step)

- **Windows (guided installer with auto Python 3.12 + Desktop shortcut):**
  - First run (recommended): double-click **`install_windows.bat`** (GUI) or **`install_windows_cli.bat`** (terminal installer) — automatically detects or installs a compatible Python `3.10–3.13` (`3.12` recommended with prebuilt binary wheels, side-by-side without touching system Python 3.14/3.15), creates `.venv`, installs dependencies, and optionally adds a **`BioTop Studio`** Desktop shortcut.
  - Daily launch: double-click **`start_windows.bat`** (or run in PowerShell/cmd):
    ```bat
    install_windows.bat       :: GUI installer (or install_windows_cli.bat for terminal mode)
    start_windows.bat
    ```
    *(If no compatible Python `3.10–3.13` is found, `start_windows.bat` automatically starts the guided installer.)*
- **macOS / Linux (with app icon & launcher shortcut):**
  ```bash
  ./start_mac_linux.sh
  # or install only the app icon / Desktop launcher (macOS .app / Linux .desktop):
  ./start_mac_linux.sh --install-desktop
  # or directly:
  python3 start.py
  ```
  *(First run automatically creates `.venv`, installs dependencies, and opens your browser. Hardware diagnostics: `python3 start.py --doctor`. Safe update preserving `workspace/` and `.env`: `python3 start.py --update`.)*

- **Docker (Linux / macOS / Windows):**
  ```bash
  docker compose up --build
  ```

- **Manual alternative (Linux):**
  ```bash
  ./run_studio.sh --host 127.0.0.1 --port 8080
  ```

Once running, open:
- **3D Studio:** `http://127.0.0.1:8080/`
- **Offline User & API Docs (EN / PL):** `http://127.0.0.1:8080/help?lang=en`
- **Interactive API Docs (Swagger / ReDoc):** `http://127.0.0.1:8080/docs` and `http://127.0.0.1:8080/redoc`

### 2. External Program Control (SDK / CLI / REST)

#### Python SDK (`BiotopoClient`)
```python
from biotopo import BiotopoClient

with BiotopoClient("http://127.0.0.1:8080") as client:
    res = client.run_pipeline(
        preset_id="femur_cantilever",
        target_size_mm=(160.0, 50.0, 80.0),
        stop_at_stage=4,
        render_preview=True,
    )
    print("SF:", res["solver_meta"]["safety_factor"])
    client.download_file("stl", "bracket.stl")
```

#### Remote CLI (`biotop_cli.sh` / `biotopo.cli`)
```bash
./biotop_cli.sh health
./biotop_cli.sh run --preset femur_cantilever --size 160 50 80 --stage 4 --preview
./biotop_cli.sh download stl ./result.stl
```

#### HTTP REST (`curl` / any language)
```bash
curl -fsS http://127.0.0.1:8080/api/health
curl -fsS -X POST http://127.0.0.1:8080/api/pipeline/run \
  -H "Content-Type: application/json" \
  -d '{"preset_id":"femur_cantilever","stop_at_stage":4,"render_preview":true}'
```

---

## Documentation, Media Kit & Examples (EN / PL)

- 📖 **User Guide (Web UI):** [English (`USER_GUIDE_EN.md`)](docs/USER_GUIDE_EN.md) · [Polski (`INSTRUKCJA_UZYTKOWNIKA.md`)](docs/INSTRUKCJA_UZYTKOWNIKA.md) — covers the 4-stage pipeline, Zero-Bias paradigm, FEM/SKO morphogenesis, 12 structural forms & 14 nature patterns, **Formwork casting molds**, `bionic_flair` slider, A/B/C Variant Gallery, materials, Conversational Parameter Assistant, AI/Critic feedback loop with honest provider status, 3D viewport, FDM nozzle wall audit, bionic print splitting, and FreeCAD/Blender export.
- 🤖 **AI Assistants & OpenClaw (`biotopo.ai_exchange.v1`):** [English (`AI_ASSISTANTS_GUIDE_EN.md`)](docs/AI_ASSISTANTS_GUIDE_EN.md) · [Polski (`INSTRUKCJA_ASYSTENTOW_AI.md`)](docs/INSTRUKCJA_ASYSTENTOW_AI.md) — bidirectional exchange with **OpenClaw**, **Antigravity IDE**, **Claude**, web chats, Parameter Assistant, and bot automation (`/llms.txt`, `/api/ai/exchange/*`, `/api/ai/assistant/*`, `./biotop_cli.sh exchange`).
- 🔌 **API Client & External Interfaces Guide:** [English (`API_CLIENT_GUIDE_EN.md`)](docs/API_CLIENT_GUIDE_EN.md) · [Polski (`INSTRUKCJA_KLIENTA_API.md`)](docs/INSTRUKCJA_KLIENTA_API.md) — full REST API reference, `BionicSpec` schema, Python SDK (`BiotopoClient`), Remote CLI, `BIOTOPO_API_KEY` authentication, CORS, and MCP server.
- ✅ **Release & Security:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)
- 🦞 **Ready-to-Use OpenClaw Integration ([`integrations/openclaw/`](integrations/openclaw/)):**
  ```bash
  ./integrations/openclaw/install_openclaw_skill.sh --global
  ./biotop_cli.sh exchange export --preview --out model.biotop-exchange.json
  ```
- 🧪 **Runnable Examples ([`examples/`](examples/)):**
  - [`examples/api_quickstart.py`](examples/api_quickstart.py) — full step-by-step pipeline via `BiotopoClient`
  - [`examples/api_custom_bracket.py`](examples/api_custom_bracket.py) — custom `BionicSpec` geometry + validation + `run_pipeline`
  - [`examples/api_client_curl.sh`](examples/api_client_curl.sh) — Bash/`curl` automation
  - [`examples/api_client_node.mjs`](examples/api_client_node.mjs) — Node.js 18+ (`fetch`) client

---

## Project Structure

- [`main.py`](main.py) — main entry point for the FastAPI server and headless CLI mode
- [`biotopo/web/app.py`](biotopo/web/app.py) — FastAPI backend, OpenAPI, API auth middleware, CORS, and 4-stage pipeline
- [`biotopo/web/static/index.html`](biotopo/web/static/index.html) and [`biotopo/web/static/js/render_studio.js`](biotopo/web/static/js/render_studio.js) — 3D Web UI (Three.js + 3D Render Studio with IBL/shadows/15 PBR profiles/4 lighting presets + X-Ray/CT Scan + Cinema Mode + Studio PNG + WebM)
- [`biotopo/web/static/help.html`](biotopo/web/static/help.html) — built-in offline documentation viewer (`/help`)
- [`biotopo/client.py`](biotopo/client.py) — lightweight Python SDK (`BiotopoClient`)
- [`biotopo/cli.py`](biotopo/cli.py) and [`biotop_cli.sh`](biotop_cli.sh) — remote CLI interface
- [`biotopo/mcp_server.py`](biotopo/mcp_server.py) — MCP server (`biotopo-studio`, **20 tools** including `biotopo_final_check` and `biotopo_coating_audit`) for AI agents
- [`biotopo/models.py`](biotopo/models.py) — Pydantic `BionicSpec`, `FormworkSettings` models, and 11 built-in presets (including formwork and casting molds)
- [`biotopo/materials.py`](biotopo/materials.py) — database of 15 structural/printing materials and gravity presets
- [`biotopo/formwork_materials.py`](biotopo/formwork_materials.py) — database of 14 pourable fill materials (PU foams, 2K resins, concrete/UHPC, gypsum, silicone), 9 fiber/rebar reinforcements, plus composite, hydrostatic pressure, and exotherm calculators
- [`biotopo/ai/param_assistant.py`](biotopo/ai/param_assistant.py) — conversational Parameter Assistant (multi-provider + offline fallback)
- [`biotopo/engine/`](biotopo/engine/) — dual-scale **FFT RVE** homogenization (`fft_homogenization.py`), Hex8 FEM solver (including two-material `final_check`, climate/thermal/modal/coating loads, and optimizer symmetry), **SGLD** + **GA / Pareto / MAP-Elites**, **3D Wolff** streamlines & growth phase (`wolff_fields.py`), **Murray** vascular channels (`vascular.py`), architectural statics creators (`arch_statics.py`, `shell_formfinding.py`, `tree_statics.py`), SDF synthesis, formwork & multi-sector molds (`formwork.py`, `modular_mold.py`), **`coated_skeleton.py`**, portable acceleration (**`compute_backend.py` / `narrow_band_sdf.py` / `gpu_kernels_wgpu.py`**), B-Rep precision (`manifold3d`), and 4-view preview renderer
- [`biotopo/print3d/`](biotopo/print3d/) — FDM nozzle DfAM analysis, automatic bed orientation, **`Splitter 2.0` (`interlocking.py`: 5 interlocking bionic joinery families + `assembly_manifest.json`)**, multi-material **FGM `.3mf` export (`export_3mf.py`)**, and closed-loop **Reality Bridge** (`reality_bridge.py`: calibration coupons & 5 empirical compensation factors)
- [`biotopo/bridges/`](biotopo/bridges/) — FreeCAD 1.1 and Blender 4.2 bridges
- [`tests/`](tests/) — automated test suite (`pytest`)

---

## Scientific Lineage

The topology optimization, continuum mechanics, differential geometry, and bionic morphogenesis algorithms in BioTop Studio build directly on the work of pioneers in biomechanics, mathematics, physics, and structural architecture:

- **Julius Wolff** — *Wolff's Law* (bone density adaptation along principal stress trajectories).
- **Rik Huiskes** — mathematical modeling of strain-energy-driven bone remodeling (with *lazy zone*).
- **Claus Mattheck** — *SKO (Soft Kill Option)*, which imitates the remodelling of bone, and *CAO (Computer Aided Optimization)*, which imitates tree growth and relieves notch stress ($K_t$).
- **Cecil D. Murray** — *Murray's Law* governing optimal branching hierarchy and diameter scaling in vascular/transport networks.
- **Martin P. Bendsøe & Ole Sigmund** — *SIMP (Solid Isotropic Material with Penalization)* method forming the foundation of modern FEM topology optimization.
- **Richard von Mises** — distortion-energy failure hypothesis (von Mises equivalent stress criterion in limit-state design).
- **Yves Bouligand** — helicoidal composite microstructures (*Bouligand helicoid plywood*) providing fracture toughness in crustacean shells.
- **Alan Turing** — morphogenesis and self-organizing reaction-diffusion patterns in biological systems.
- **D'Arcy Wentworth Thompson** — *On Growth and Form*, linking physical geometry with biological morphology.
- **Ernst Haeckel** — *Kunstformen der Natur* and the micro-architecture of silica diatoms and *Radiolaria*.
- **Antoni Gaudí** — natural catenary arches and inverted funicular models working in pure compression.
- **Frei Otto** — ultralight tensioned membranes, anticlastic shells, and minimal soap-film networks.
- **Santiago Calatrava** — biomorphic structural skeletons, spatial ribs, and expressive truss-arch systems.
- **Neri Oxman** — *Material Ecology*, functionally graded materials (FGM), and synthesis of variable-stiffness porous structures.
- **Buckminster Fuller** — geodesic domes, *diagrid* shells, and maximum spatial stiffness at minimum mass.
- **Alan Hugh Schoen** — discovery of the **Gyroid (TPMS)** periodic minimal surface with exceptional strength-to-weight efficiency.
- **Hermann Schwarz** — triply periodic minimal surfaces **Schwarz P** and **Schwarz D** (*Diamond TPMS*).
- **Georgy Voronoi & Joseph Plateau** — Voronoi tessellations and Plateau's laws of equilibrium in cellular foams and minimal films.
- **Gabriel Taubin** — volume-preserving triangular mesh smoothing ($\lambda|\mu$ *Taubin smoothing*).
- **Oliver Heaviside** — smooth Heaviside step projection for sharpening density boundaries in topology filtering.

---

## Running Tests

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -v
```

Additional contributor guidelines (`.venv` setup, PR checklist, Zero-Bias protection) are documented in [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## License

**BIOTOP / BioTop Studio** is distributed under a **Dual-License** model — see [`LICENSE`](LICENSE):

- **Noncommercial use:** free for noncommercial, scientific, academic, educational, and hobbyist use under the **PolyForm Noncommercial License 1.0.0**.
- **Commercial use:** any commercial, for-profit, or commercial-entity deployment requires **prior written permission and an individual commercial license from the author** ([QuantumIdea.pl](https://quantumidea.pl) / [QuantumIdea.tech](https://quantumidea.tech)).
