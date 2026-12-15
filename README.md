# BIOTOP — BioTop Studio (Organic Creation / Creating Instead of 3D Printing)

![BIOTOP Hero Showcase](docs/showcase/03_biotop_hero_banner.png)

> 🌐 **Language / Język:** 🇬🇧 English (below) · 🇵🇱 **[Polski (`README_PL.md`)](README_PL.md)**
>
> **`v1.2.0`** | **`Python 3.10+`** | **`Hex8 FEM · SGLD · Memetic GA/MAP-Elites`** | **`Wolff 3D · Murray SDF · Formwork · Reality Bridge`** | **Dual-License: [`PolyForm NC 1.0.0 / Commercial`](LICENSE)**
>
> 🌐 **[QuantumIdea.pl](https://quantumidea.pl)** · **[QuantumIdea.tech](https://quantumidea.tech)** · ✨ **[Project Soul](docs/PROJECT_SOUL_EN.md)** · 📋 **[Changelog](CHANGELOG.md)** · 🤝 **[Contributing](CONTRIBUTING.md)** · 🔒 **[Security](SECURITY.md)**

Bionic 3D engineering environment combining dual-scale **Hex8 FEM** topology optimization, stress-driven **SKO** morphogenesis, **Formwork** casting/mold synthesis, **DfAM** 3D-print preparation, a bioluminescent 3D Web UI (with automatic `PL | EN` localization), multi-agent AI support, and a full suite of external interfaces (**HTTP REST/OpenAPI**, **Python SDK**, **Remote CLI**, **MCP**).

---

## ⬇️ Download & Install (Latest Release)

👉 **[Download Latest Release (`v1.2.0`)](https://github.com/inzbomba/BioTop-Revolution/releases/latest)**

> **Tip — Not sure which file to pick?** Ignore `Source code (zip/tar.gz)` at the bottom of Releases — download the single installer for your OS from the table below:

| System | What to download (from Releases) | How to install (1 step) | Daily launch |
| :--- | :--- | :--- | :--- |
| **Windows** | `BioTopStudio-Setup-1.2.0.exe` *(recommended 1-click installer)* | Double-click the `.exe` and follow the wizard (auto-installs Python 3.12 + `.venv` + Desktop shortcut). *From ZIP/source:* double-click `install_windows.bat` (GUI) or `install_windows_cli.bat` (terminal). | Desktop / Start Menu shortcut **BioTop Studio** or `start_windows.bat` |
| **macOS** | `BioTopStudio-1.2.0-macos.dmg` | Open `.dmg`, drag **BioTop Studio.app** to **Applications**, and launch. *From source:* `./install_mac_linux.sh`. | **BioTop Studio.app** or `./start_mac_linux.sh` |
| **Linux** | `biotop-studio_1.2.0_all.deb` *(Ubuntu/Debian)* or `BioTopStudio-1.2.0-linux.tar.gz` | `.deb`: `sudo apt install ./biotop-studio_*.deb` · `.tar.gz`: extract and run `./install_mac_linux.sh`. | App Menu **BioTop Studio** or `./start_mac_linux.sh` |

---

## Showcase — Morphogenesis & 3D Wolff Stress Streamlines

| SGLD Morphogenesis + Wolff's Law (Growth Timeline) | 360° Turntable & 3D Wolff Stress Streamlines |
| :---: | :---: |
| ![BIOTOP Morphogenesis Growth](docs/showcase/01_morphogenesis_growth.gif) | ![BIOTOP Wolff Streamlines Turntable](docs/showcase/02_wolff_turntable.gif) |
| *Iterative load-bearing evolution with captured `growth_frames`* | *Principal tension (amber) and compression (cyan) trajectories on bionic geometry* |

> **🎬 3D Render Studio, Cinema Mode & `.webm` Capture:** The built-in 3D viewport features **3D Render Studio** (procedural Z-up IBL, real-time soft shadows `☀️ Shadows`, 15 material-aware PBR profiles, 4 lighting presets: `BioLab`, `Studio`, `Clay`, `Dramatic`, live **🦴 X-Ray** and animated **🔬 CT Scan** interior inspection), **Cinema Mode** with an engineering telemetry HUD, 1-click **📸 Studio PNG** snapshot export, and automatic 360° **`biotop_showcase.webm`** turntable capture (local `*.webm` captures are ignored by `.gitignore`, while curated showcase assets live in [`docs/showcase/`](docs/showcase/)).

---

## 4 Breakthrough Pillars (*Organic Creation*)

1. **Zero-Bias Conceptual Mode, Two-Material Skin+Core FEM & Architectural Scale-Model Mode:**
   - Strict separation between pure physical optimization (`conceptual` — zero printer-bed or nozzle constraints) and hard DfAM auditing (`print_3d`), with **internal core architectures** (`internal_core_mode`), **Two-Material Skin+Core Voxel FEM** (`final_check` separating continuous outer skin vs enclosed core pockets with composite mass), **`optimizer.symmetry`** mirror filtering, **Core Efficiency (Bone Index)** metrics, **🦴 X-Ray (RTG)** / **🔬 CT Scan** inspection, plus tension/compression asymmetry, eigenfrequency, and buckling support.
   - **Architectural & Scale-Model (`scale_model_mode`) Workflow:** nozzle-aware auto-thickening with 1:1 full-scale delta report, `flat_top` roof plates, distributed `surface_pressure_kpa` loads, top-down plate stress map & skylight cutouts (`/api/plate_stress_map`), `skeleton.json` curve/node graph export, `1920×1080+` transparent single-view preview renders, and 3D force-equilibrium arboreal tree supports (`/api/architectural/tree_support`).
2. **SGLD + Memetic Genetic Algorithm (`GA`) / Pareto / MAP-Elites:**
   - Escapes local minima using exploratory **SGLD** perturbations (**Cosine Annealing**, **Spatial Dropout**, reproducible **Seed**) and evolves non-obvious solution families across a Pareto front and MAP-Elites diversity archive.
3. **3D Wolff Stress Streamlines, Growth Timeline & Murray Vascular Channels:**
   - Traces 3D principal stress trajectories (`trace_wolff_streamlines`) with animated WebGL flow pulses, `.biotop.field.npz` tensor field export, and hierarchical Murray-law internal channels (`build_murray_vascular_sdf`).
4. **Formwork (Lost/Peel-Away/2-Part/Open-Top Molds), Multi-Criteria Orientation & Reality Bridge:**
   - Printable lost, peel-away, 2-part ZIP, and **`open_top`** single-piece casting molds with demolding undercut/draft analysis, rheology-safe port sizing (`auto_adjust_ports_for_flow`), and a composite calculator for **14 fill materials** (including structural **gypsum**) and **9 reinforcements**, multi-criteria print orientation (`-Z` upside-down, tipping/stability ratio, bed contact area, support mark locations) + custom plane splitting (`custom_cut_axis`, `custom_cut_points`, `auto_lay_flat`), and **Reality Bridge** physical `65×28×8 mm` calibration coupons.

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
- 🤖 **AI Assistants & OpenClaw (`biotopo.ai_exchange.v1`):** [English (`AI_ASSISTANTS_GUIDE_EN.md`)](docs/AI_ASSISTANTS_GUIDE_EN.md) · [Polski (`INSTRUKCJA_ASYSTENTOW_AI.md`)](docs/INSTRUKCJA_ASYSTENTOW_AI.md) — bidirectional exchange with **OpenClaw**, **Antigravity IDE**, **Claude**, web chats, Parameter Assistant (including Grok Bot bridge), and bot automation (`/llms.txt`, `/api/ai/exchange/*`, `/api/ai/assistant/*`, `./biotop_cli.sh exchange`).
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
- [`biotopo/mcp_server.py`](biotopo/mcp_server.py) — MCP server (`biotopo-studio`) for AI agents
- [`biotopo/models.py`](biotopo/models.py) — Pydantic `BionicSpec`, `FormworkSettings` models, and 11 built-in presets (including formwork and casting molds)
- [`biotopo/materials.py`](biotopo/materials.py) — database of 15 structural/printing materials and gravity presets
- [`biotopo/formwork_materials.py`](biotopo/formwork_materials.py) — database of 14 pourable fill materials (PU foams, 2K resins, concrete/UHPC, gypsum, silicone), 9 fiber/rebar reinforcements, plus composite, hydrostatic pressure, and exotherm calculators
- [`biotopo/ai/param_assistant.py`](biotopo/ai/param_assistant.py) — conversational Parameter Assistant (multi-provider + Grok Bot bridge + offline fallback)
- [`biotopo/engine/`](biotopo/engine/) — Hex8 FEM solver, exploratory perturbation mechanisms (**SGLD** with **Cosine Annealing**, **Spatial Dropout**, and reproducible **Seed** to escape local minima), **Genetic Algorithm (`GA`)** / Pareto / MAP-Elites for evolutionary discovery of non-obvious topologies, **3D Wolff** stress streamlines & growth timeline (`wolff_fields.py`), **Murray** vascular channels (`vascular.py`), SDF synthesis (12 structural forms, zonal `mode_hint`, 3D EDT voxel wall-thickness audit), casting/formwork engine (`formwork.py`: lost, peel-away V-groove, 2-part ZIP mold), B-Rep precision (`manifold3d`), 4-view preview renderer
- [`biotopo/print3d/`](biotopo/print3d/) — FDM nozzle DfAM analysis, automatic bed orientation, bionic print splitting (5 seam styles, assembly clearance, *Stress-Guided Cut*, Ø4.2 mm alignment pins), and **Reality Bridge** (`reality_bridge.py`: calibration coupons and empirical compensation)
- [`biotopo/bridges/`](biotopo/bridges/) — FreeCAD 1.1 and Blender 4.2 bridges
- [`tests/`](tests/) — automated test suite (`pytest`)

---

## Scientific Lineage

The topology optimization, continuum mechanics, differential geometry, and bionic morphogenesis algorithms in BioTop Studio build directly on the work of pioneers in biomechanics, mathematics, physics, and structural architecture:

- **Julius Wolff** — *Wolff's Law* (bone density adaptation along principal stress trajectories).
- **Rik Huiskes** — mathematical modeling of strain-energy-driven bone remodeling (with *lazy zone*).
- **Claus Mattheck** — *SKO (Soft Kill Option)* and *CAO (Computer Aided Optimization)* methods inspired by tree growth and notch-stress ($K_t$) reduction.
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
