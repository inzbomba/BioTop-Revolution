# BIOTOP — BioTop Studio (Organic Creation / Creating Instead of 3D Printing)

![BIOTOP Hero Showcase](docs/showcase/03_biotop_hero_banner.png)

> 🌐 **Language / Język:** 🇬🇧 English (below) · 🇵🇱 **[Polski (`README.md`)](README.md)**
>
> **`v1.0.0`** | **`Python 3.10+`** | **`Hex8 MES · SGLD · Memetic GA/MAP-Elites`** | **`Wolff 3D · Murray SDF · Formwork · Reality Bridge`** | **Dual-License: [`PolyForm NC 1.0.0 / Commercial`](LICENSE)**
>
> 🌐 **[QuantumIdea.pl](https://quantumidea.pl)** · **[QuantumIdea.tech](https://quantumidea.tech)** · ✨ **[Project Soul](docs/PROJECT_SOUL_EN.md)** · 📋 **[Changelog](CHANGELOG.md)** · 🤝 **[Contributing](CONTRIBUTING.md)** · 🔒 **[Security](SECURITY.md)**

Bionic 3D engineering environment combining dual-scale **Hex8 FEM** topology optimization, stress-driven **SKO** morphogenesis, **Formwork** casting/mold synthesis, **DfAM** 3D-print preparation, a bioluminescent 3D Web UI (with automatic `PL | EN` localization), multi-agent AI integration, and external interfaces (**HTTP REST/OpenAPI**, **Python SDK**, **Remote CLI**, **MCP**).

---

## Showcase — Morphogenesis & 3D Wolff Stress Trajectories

| SGLD Morphogenesis + Wolff's Law (Growth Timeline) | 360° Turntable & 3D Wolff Stress Streamlines |
| :---: | :---: |
| ![BIOTOP Morphogenesis Growth](docs/showcase/01_morphogenesis_growth.gif) | ![BIOTOP Wolff Streamlines Turntable](docs/showcase/02_wolff_turntable.gif) |
| *Iterative load-bearing evolution with captured `growth_frames`* | *Principal tension (amber) and compression (cyan) trajectories* |

> **🎬 3D Render Studio, Cinema Mode & `.webm` Capture:** The built-in viewport features a lightweight **3D Render Studio** (procedural Z-up IBL, real-time `Shadows`, 15 material-aware PBR profiles, 4 lighting presets: `BioLab`, `Studio`, `Clay`, `Dramatic`, live **🦴 X-Ray** & animated **🔬 CT Scan** interior inspection), **Cinema Mode** with engineering telemetry HUD, and 1-click **📸 Studio PNG** snapshot plus 360° **`biotop_showcase.webm`** turntable capture.

---

## 4 Breakthrough Pillars (*Organic Creation*)

1. **Zero-Bias Conceptual Mode, 9 Internal Core Architectures (`internal_core_mode`) & Asymmetric FEM:**
   - **Conceptual Mode (`conceptual`)** is a *prelude to future technologies (zero manufacturing constraints)* — optimizing pure physics across **9 internal core architectures** (trabecular bone, TPMS minimal, cellular spinodoid, pneumatic avian septa, hollow shell/tube, micro-truss, FGM field, fractal vascular, monolithic solid) with **Core Efficiency (Bone Index)**, **Technology Gap** notices, and **🦴 X-Ray / 🔬 CT Scan** viewport inspection. **3D Print Mode (`print_3d`)** is the only mode enforcing real-world printer bed, nozzle, overhang, and formwork constraints, alongside tension/compression asymmetry, eigenfrequency, and buckling analysis.
2. **SGLD + Memetic Genetic Algorithm (`GA`) / Pareto / MAP-Elites:**
   - Escapes local minima using exploratory **SGLD** perturbations (**Cosine Annealing**, **Spatial Dropout**, reproducible **Seed**) and evolves diverse solution families across a Pareto front and MAP-Elites archive.
3. **3D Wolff Stress Streamlines, Growth Timeline & Murray Vascular Channels:**
   - Traces 3D principal stress trajectories (`trace_wolff_streamlines`) with animated WebGL flow pulses, `.biotop.field.npz` tensor export, and hierarchical Murray-law internal channels (`build_murray_vascular_sdf`).
4. **Formwork (Lost/Peel-Away/2-Part ZIP Molds) & Reality Bridge:**
   - Printable molds with composite calculators for **14 fill materials** and **9 reinforcements**, plus **Reality Bridge** physical `65×28×8 mm` calibration coupons compensating real printer shrinkage and tolerances.

---

## Quick Start (Windows / macOS / Linux / Docker)

**100% local & free out of the box:** the FEM solver, 3D bionic SDF generator, DfAM audit, Formwork, Reality Bridge, and 3D Web UI all run offline with zero cloud API keys required (cloud AI keys are optional). The **`auto`** hardware profile automatically detects your host RAM and CPU threads to pick safe solver settings.

### 1. Launch Web UI (1 Step)

- **Windows (guided installer with auto Python 3.12 + Desktop shortcut):**
  - First-time setup (recommended): double-click **`install_windows.bat`** — automatically detects or installs Python `3.10–3.13` (recommended `3.12` with prebuilt scientific wheels, side-by-side without touching Python 3.14/3.15), creates `.venv`, installs dependencies (`--prefer-binary`), and optionally creates a **`BioTop Studio`** Desktop shortcut.
  - Daily launch: double-click **`start_windows.bat`** (or run in PowerShell/cmd):
    ```bat
    install_windows.bat
    start_windows.bat
    ```
    *(If no compatible Python `3.10–3.13` is found, `start_windows.bat` automatically launches the guided installer.)*
- **macOS / Linux (with app icon & launcher shortcut):**
  ```bash
  ./start_mac_linux.sh
  # or install just the app icon / Desktop launcher (macOS .app / Linux .desktop):
  ./start_mac_linux.sh --install-desktop
  # or directly:
  python3 start.py
  ```
  *(First run automatically creates `.venv`, installs dependencies, and opens your browser. Check host hardware: `python3 start.py --doctor`. Update safely while keeping `workspace/` and `.env`: `python3 start.py --update`.)*

- **Docker (Windows / macOS / Linux):**
  ```bash
  docker compose up --build
  ```

Once running, open:
- **3D Studio:** `http://127.0.0.1:8080/`
- **Offline User & API Docs (EN / PL):** `http://127.0.0.1:8080/help?lang=en`
- **Interactive API Docs (Swagger / ReDoc):** `http://127.0.0.1:8080/docs` and `http://127.0.0.1:8080/redoc`

---

## 2. External Automation (SDK / CLI / REST)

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

#### Remote CLI (`biotopo.cli`)
```bash
python -m biotopo.cli health
python -m biotopo.cli run --preset femur_cantilever --size 160 50 80 --stage 4 --preview
python -m biotopo.cli download stl ./result.stl
```

#### HTTP REST (`curl`)
```bash
curl -fsS http://127.0.0.1:8080/api/health
curl -fsS -X POST http://127.0.0.1:8080/api/pipeline/run \
  -H "Content-Type: application/json" \
  -d '{"preset_id":"femur_cantilever","stop_at_stage":4,"render_preview":true}'
```

---

## Documentation & Examples (EN / PL)

- ✨ **Project Soul (PL / EN):** [English (`PROJECT_SOUL_EN.md`)](docs/PROJECT_SOUL_EN.md) · [Polski (`DUSZA_PROJEKTU.md`)](docs/DUSZA_PROJEKTU.md)
- 📖 **User Guide:** [English (`USER_GUIDE_EN.md`)](docs/USER_GUIDE_EN.md) · [Polski (`INSTRUKCJA_UZYTKOWNIKA.md`)](docs/INSTRUKCJA_UZYTKOWNIKA.md)
- 🔌 **API Client & MCP Guide:** [English (`API_CLIENT_GUIDE_EN.md`)](docs/API_CLIENT_GUIDE_EN.md) · [Polski (`INSTRUKCJA_KLIENTA_API.md`)](docs/INSTRUKCJA_KLIENTA_API.md)
- 🤖 **AI Assistants & OpenClaw (`biotopo.ai_exchange.v1`):** [English (`AI_ASSISTANTS_GUIDE_EN.md`)](docs/AI_ASSISTANTS_GUIDE_EN.md) · [Polski (`INSTRUKCJA_ASYSTENTOW_AI.md`)](docs/INSTRUKCJA_ASYSTENTOW_AI.md)
- 🧪 **Examples ([`examples/`](examples/)):** [`api_quickstart.py`](examples/api_quickstart.py), [`api_custom_bracket.py`](examples/api_custom_bracket.py), [`api_client_curl.sh`](examples/api_client_curl.sh), [`api_client_node.mjs`](examples/api_client_node.mjs)
- ✅ **Project Policies:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)

---

## Running Tests

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -v
```

---

## License

**BIOTOP / BioTop Studio** is dual-licensed — see [`LICENSE`](LICENSE):
- **Noncommercial use:** free for noncommercial, academic, scientific, educational, and hobbyist use under **PolyForm Noncommercial License 1.0.0**.
- **Commercial use:** requires a separate written commercial license from the author ([QuantumIdea.pl](https://quantumidea.pl) / [QuantumIdea.tech](https://quantumidea.tech)).
