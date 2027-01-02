# User Guide — BIOTOP (BioTop Studio)

**BIOTOP — Organic Creation** is an engineering environment for biomimetic 3D design, two-scale 3D Finite Element topology optimization (**Hex8 FEM**), and Design for Additive Manufacturing (**DfAM**). It combines AI-assisted geometry synthesis (local models, CLI, APIs, and Antigravity MCP integration), nature-inspired physics, and CAD/3D export (STL, OBJ, PLY, STEP, FreeCAD, Blender).

---

## Table of Contents

1. [Requirements and Launching the Application](#1-requirements-and-launching-the-application)
2. [4-Stage Pipeline Concept and *Character-First* Strategy](#2-4-stage-pipeline-concept-and-character-first-strategy)
3. [Web UI Overview](#3-web-ui-overview)
4. [Tab 1: ✨ AI Designer, Character, Presets & Critic Loop](#4-tab-1--ai-designer-character-presets--critic-loop)
5. [Tab 2: 🌍 Material & Loads](#5-tab-2--material--loads)
6. [Tab 3: 🧬 Bionics & Mesh](#6-tab-3--bionics--mesh)
7. [Conceptual Origin (`QuantumIdea.pl` & `QuantumIdea.tech`), 💡 Idea & Patterns Tab, Neural Exploration & GA](#7-conceptual-origin-quantumideapl--quantumideatech--idea--patterns-tab-neural-exploration--ga)
8. [Central 3D Viewport and Inspection Tools](#8-central-3d-viewport-and-inspection-tools)
9. [Right Analytics Panel (FEM, DfAM, Print Bed, Zones)](#9-right-analytics-panel-fem-dfam-print-bed-zones)
10. [Saving Projects, Export, and FreeCAD / Blender Integration](#10-saving-projects-export-and-freecad--blender-integration)
11. [Practical Step-by-Step Workflows](#11-practical-step-by-step-workflows)
12. [Troubleshooting (FAQ)](#12-troubleshooting-faq)

---

## 1. Requirements and Launching the Application

### System Requirements
- **Operating System:** Linux, macOS, or Windows (Python 3.10+, 3.11–3.12 recommended, or Docker).
- **Optional External Tools:**
  - **FreeCAD 1.1 (`freecad` / `freecadcmd`)** — for exporting `.FCStd` and `.STEP` files and launching the CAD desktop window.
  - **Blender 4.2 (`blender`)** — for exporting `.blend` scenes and opening live previews in Blender.
  - **Ollama** (`127.0.0.1:11434`) or **Claude Code CLI** (`claude`) — for local or subscription-based AI design without API token billing.
  - **Optional Environment Variables for Paid AI APIs:** `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`. The easiest way is to enter a key in the program: **Who makes it** → **Connect**.

### Starting and Stopping the Server

1. **Cross-Platform Launcher (Windows / macOS / Linux / Docker):**
   ```bash
   # Windows:
   install_windows.bat   # first-time setup (auto Python 3.12 + .venv + shortcut)
   start_windows.bat     # daily launch

   # macOS / Linux:
   ./start_mac_linux.sh
   # or:
   python3 start.py
   python3 start.py --doctor   # hardware/profile diagnostics
   python3 start.py --update   # update while preserving workspace/ and .env

   # Docker:
   docker compose up --build
   ```
   Project files and logs are stored in `workspace/`.

2. **Directly from Terminal (`run_studio.sh` or `main.py`):**
   ```bash
   ./run_studio.sh --host 127.0.0.1 --port 8080
   ```
   Once started, open **`http://127.0.0.1:8080`** in your browser.

3. **Headless CLI Mode (`main.py`):**
   ```bash
   .venv/bin/python main.py --preset femur_cantilever --export-cad
   .venv/bin/python main.py --prompt "PETG bracket for 250 N" --provider heuristic_bionic
   ```

4. **Shutting Down from the Browser:**
   Click the red **`⏻`** button in the top-right header — it sends a graceful shutdown request (`POST /api/server/shutdown`).

---

## 2. 4-Stage Pipeline Concept and *Character-First* Strategy

Every project in BIOTOP progresses through **4 decoupled computational stages**:

| Stage | UI Label | What the System Does | Typical Time / Purpose |
| :--- | :--- | :--- | :--- |
| **Stage 1** | **1. Concept & Dimensions** | Creates an instant domain sketch (`bounding_box_mm`), boundary/load zones (`zones`), and organic curves (`strokes`), and checks printer bed fit. | Fractions of a second. Ideal for verifying proportions and dimensions before heavy computation. |
| **Stage 2** | **2. 3D FEM Physics** | Runs the two-scale **Hex8 FEM** solver + topology optimization using the homogenized stiffness of the selected bionic pattern, generating a voxel stress preview (`latest_fem_preview.ply`). | Seconds. Lets you evaluate the safety factor `SF` and force paths. |
| **Stage 3** | **3. HD Mesh & CAD** | Generates a smooth 3D mesh (Tight-AABB SDF + Taubin smoothing) and applies exact B-Rep CAD booleans (`manifold3d`: bolt holes, flat base cut, hollow shell). | A few to tens of seconds depending on quality (`draft`..`ultra`). |
| **Stage 4** | **4. 3D Print & Split** | Performs **DfAM** printability analysis (watertightness, mass, volume, cost in PLN, optimal bed orientation, overhangs, supports, print time, and 3D voxel EDT nozzle wall-thickness audit) and optionally splits the part with bionic interlocking seams (or flat cut), clearance, stress-guided plane shifting, and `Ø4.2 mm` dowel pin sockets. | Seconds. Ready-to-slice `.stl` / `.zip` files. |

> **Important:** The server caches Stage 2 (FEM) and Stage 3 (Mesh) results. If you only change the printer profile, nozzle diameter, or bed size in Stage 4, FEM and meshing are **not recomputed** — updates finish in a fraction of a second.

### *Character-First Two-Scale FEM* Strategy
Unlike traditional tools that optimize a uniform solid block and only apply a surface texture afterwards, BIOTOP lets you choose the **bionic character** (e.g., *Trabecular Bone*, *Voronoi 3D*, *Gyroid*) and **construction form** (e.g., *Solid Shell*, *Openwork Lattice*, *Geodesic Diagrid*, *Ribbed Monocoque*, *Tension Membrane*, *Hyper-Spatial 3D*, or zonal form mix) up front. Already in Stage 2, the FEM solver accounts for the effective stiffness and stress concentration of that microstructure, and between AI iterations **FEM-guided SKO morphogenesis** thickens high-$K_t$ stress hotspots, slims dead zones, and grows spatial arches and gussets.

### First-Principles (Zero-Bias) Design Paradigm & Project Soul
BIOTOP is built around a paradigm shift in design and manufacturing: instead of repeating traditional CAD habits (orthogonal blocks, unnecessary monoliths, symmetry out of habit), we design from **first principles of physics** for true structural optimality (**Zero-Bias**). **Nature** serves as a liberating pattern to break free from legacy design habits.

> **Project Soul — Prelude to future technologies (zero manufacturing constraints):**
> - **🌌 Conceptual Mode (`design_scope = "conceptual"`):** we reject **all** constraints of today's manufacturing technologies. Instead of needless monoliths, we target **internal structures** inspired by bone (cortical shell + Wolff trabeculae), TPMS minimal surfaces, pneumatic avian septa, or a **hollow shell / tube** (matter solely on the surface, like a future wave/field-forming process). When the user requests a solid material (concrete, reinforced concrete, metal), we still ignore fabrication hurdles such as *"how to build the formwork"*.
> - **🖨️ 3D Print / Formwork Mode (`design_scope = "print_3d"`):** the **only mode** bound to real-world fabrication today (build plate, nozzle, 3D EDT wall audit, overhangs, slicer/bionic infill, drain holes, and real `Formwork` shells/molds).
> - **Interior architecture (`bionic.internal_core_mode`) & inspection:** in the **🖨️ Manufacturing** tab (both in Conceptual mode and in `bionic_infill` 3D Print mode instead of generic slicer grid infill) you can pick the internal structure, review **Core Efficiency (Bone Index)** and the **Technology Gap** notice, and inspect the inside via **🦴 X-Ray** or animated **🔬 CT Scan**.
> - Full manifesto and 9-structure interior catalog: [`PROJECT_SOUL_EN.md`](PROJECT_SOUL_EN.md) (also available at `/help?doc=soul&lang=en`).

---

## 3. Web UI Overview

The interface is organized into **5 main areas**:

1. **Header (`<header>`):**
   - **BIOTOP** logo and subtitle.
   - Language switcher **`PL`** / **`EN`**.
   - Theme switcher dark **`🌙`** / light **`☀️`**.
   - **`📁 Projects`** — opens the Project Manager (`.biotop.json`).
   - **`⚙️ FreeCAD 1.1`** and **`🎨 Blender 4.2`** — exports the project and opens it in the external 3D app.
   - Quick downloads: **`⬇️ STL (3D Print)`**, **`⬇️ STEP (Sockets)`**, **`🎨 PLY (Stress)`**.
   - **`📖 Manual`** (opens built-in offline documentation `/help` with **PL** / **EN** switcher synced with the UI) and **`🔌 API`** (opens Swagger `/docs`).
   - **`⏻`** — safely shuts down the BIOTOP server.

2. **Stepper Bar:**
   - Stage buttons `1` → `2` → `3` → `4` with colored status dots (ready / stale / pending).
   - **`🔄 Auto-rebuild`** — toggles automatic recomputation on slider changes vs. manual mode (revealing the **`⚡ Rebuild Now`** button).
   - **`Step-by-Step Mode`** — stops at **Stage 1** after loading a preset or generating with AI so you can inspect and adjust dimensions before running FEM.
   - **`▶ Next Stage`** — advances to the next uncomputed stage.
   - **`⚡ Auto 1→4`** — runs the entire pipeline straight through to Stage 4.

3. **Left Sidebar** with tabs: **✨ AI Designer**, **🌍 Material & Loads**, **🧬 Bionics & Mesh**, **🖨️ Manufacturing** (`🌌 Conceptual` vs `🖨️ 3D Print / Formwork` switcher, printer profiles, STL strategies, and `Formwork`), and **💡 Idea & Patterns** (*Idea & Wzorce*).
4. **Central 3D Viewport** (Three.js WebGL canvas with inspection toolbar and stress legend).
5. **Right Analytics Panel** (Live Activity, 3D FEM, DfAM, Print Bed & Split, Mass in Other Materials, Boundary Zones list).

---

## 4. Tab 1: ✨ AI Designer, Character, Presets & Critic Loop

### Step 1: Structural Character (AI + FEM)
- **Bionic Character (Nature Pattern) — 14 options:**
  - `auto_supreme` (`🌟 Auto-Fusion of Nature`) — adaptive combination of top strategies.
  - `hybrid_mix` (`☑️ Custom Strategy Mix`) — blend of the checkboxes selected below.
  - `trabecular_bone` (`🦴 Trabecular / Cancellous Bone + Cortex`)
  - `plant_venation` (`🌿 Plants: Leaf Venation (Victoria amazonica)`)
  - `arboreal_canopy` (`🌳 Plants: Arboreal Columns & Roots`)
  - `bamboo_nodes` (`🎋 Plants: Bamboo Culm (Nodes & Fibonacci)`)
  - `honeycomb_diatom` (`🐝 Honeycomb & Diatoms`)
  - `nautilus_spiral` (`🐚 Nautilus Shell`)
  - `euplectella_glass` (`🧽 Euplectella Glass Sponge`)
  - `bouligand_helicoid` (`🦞 Bouligand Helicoid`)
  - `voronoi_truss` (`🧬 Voronoi 3D / Open Network`)
  - `gyroid` (`🦋 Gyroid Minimal Surface (TPMS)`)
  - `schwarz_p` (`🪸 Schwarz-P Cellular (TPMS)`)
  - `solid` (`🥚 Smooth Solid`)
- **Structural Form (`construction_mode`) — 12 options (10 base modes + 2 fusion modes):**
  - `auto_supreme` (`🌟 Auto-Fusion of Forms`) — adaptive zonal fusion of structural forms driven by FEM stress & geometry.
  - `hybrid_mix` (`☑️ Custom Form Mix`) — custom blend of the checkboxes selected in **`☑️ Mix structural forms`** (`construction_modes_mix`).
  - `solid_shell` (`🧱 Solid Shell`) — closed cortical skin + infill (or hollow shell when `hollow_wall_mm > 0`).
  - `openwork_lattice` (`🕸️ Openwork / Open Lattice`) — open-through Voronoi / Gyroid / Schwarz-P lattice.
  - `skeletal_truss` (`🦴 Skeletal 3D Truss`) — macro spaceframe chords and diagrid struts.
  - `exoskeleton_ribs` (`🐚 Exoskeleton`) — hollowed pockets with prominent external ribs.
  - `double_skin` (`🛡️ Double-Skin 3D Sandwich`) — perforated outer skin with an exposed internal truss core.
  - `hyper_spatial` (`🌌 Hyper-Spatial 3D`) — out-of-envelope vaulted flying buttresses and spatial exo-cage.
  - `graded_cellular` (`🫧 Graded Cellular (FGM)`) — stress-graded porosity transitioning from solid load paths to airy cells.
  - `geodesic_diagrid` (`🔷 Geodesic Diagrid Shell (Fuller / Nervi)`) — 3-way triangulated geodesic ribs (`0°/+60°/-60°`) with openwork windows.
  - `ribbed_monocoque` (`🪶 Ribbed Monocoque (Isogrid / Smooth A + B-Surface Ribs)`) — smooth ergonomic A-surface skin paired with deep isogrid/Nervi stiffeners on the B-surface underside/rear.
  - `tension_membrane` (`🕸️ Tension Membrane & Arches (Frei Otto / Gaudí)`) — swept catenary arches supporting thin anticlastic tensioned webs.
  - **Per-element zonal override (`OrganicStroke.mode_hint`):** any organic curve (`spine`, `plate`, `ring`) in the JSON/AI spec can set an optional `mode_hint` to override the structural form locally (e.g., `solid_shell` for a seat, `geodesic_diagrid` or `ribbed_monocoque` for a backrest, `skeletal_truss` for legs), smoothly blended in the SDF.
- **3D Spatial Expansion (`0%`–`100%`)** and **`🌌 Force 3D Spatial Structure`** button: allows arches and buttresses to extend boldly outside the nominal bounding box.
- **Bionic Expression / AI Flair (`bionic_flair` `0%`–`100%`, default `55%`):** synchronized slider across Tab 1 (`leadBionicFlair`) and Tab 3 (`rngBionicFlair`) controlling both AI imagination directives and real SDF B-surface rib relief & arch undulation (while protecting smooth A-surface contact zones):
- **What the material is for (`bionic.material_purpose`, `0`–`1`, empty by default):** `0` = sparing: the program slims to the required factor with a small reserve. `0.5` or empty = as always. `1` = generous: nothing is slimmed, branches are fuller, joints softer, the seat or the table top thicker and rounded. The slider changes neither the forces nor the required factor. On a finished body it always counts from the original project, so the old value gives the old body back.
  - `≤ 30%` — **`CAD`**: restrained engineering style with clean, functional lines and minimal sculptural ornament.
  - `31%–70%` — **`Sculptural`**: balanced expressive bionics (16–22 organic curves, clear structural arches and B-surface ribs).
  - `≥ 71%` — **`Avant-Garde`**: bold organic sculpture inspired by Gaudí / Calatrava / Neri Oxman (20–28 curves and deeper sculptural relief).
- **Auto-select FEM method by character**: automatically pairs the topology optimizer with the chosen bionic pattern and form.
- **Post-Factum Rebuild**: **`🔄 Rebuild Current Model in This Character`** recomputes the existing geometry in the newly selected pattern without rewriting your prompt.

### Forces on the “AI Decisions” card
After a click on **🧠 AI Decisions** the card also shows the list **Forces**: what presses, how much and where the number comes from. A mark says whether the value is **from your description** or **assumed by the AI**.

- You can switch off every force, change its value or add your own (a weight in kg or a push from the side in N; beside newtons the program says how many kilograms that is, roughly).
- Your numbers are kept exactly. The assumptions of the AI are only a hint and do not dictate the shape.
- **Push from the side** is 10% of the weight the thing carries. This is a rule of thumb, not a standard, so you may enter your own value.
- A weight, snow or wind moved by hand in the **Physics** tab takes the place of the same force on the list. Nothing counts twice.
- After the build the list says what was really **computed**. When it is not the proposed number, you see both.
- A thing that carries nothing (a vase, a sculpture) has an empty list; the check then computes only its own weight and says so. Without an AI the program takes only the numbers of the description, and asks what the thing should hold when there are none.
- If you click **Create** without a preview, the program chooses the forces itself and shows them after the build. When you change the description, it chooses them anew.

MorfoPilot gives the same list when you ask “What forces?”, “Suggest forces” or “What should it hold?”. The button **✅ Use these forces** puts it on the card.

### 💬 MorfoPilot AI & Conversational Parameter Tuning
The legacy standalone Parameter Assistant card in **✨ AI Designer** has been consolidated into **🧬 MorfoPilot AI** (available via the **Prompt Director / MorfoPilot Spotlight** bar, the **`🧬 MorfoPilot AI (Ctrl+K)`** button in the header, and the FEM/DfAM diagnostics buttons), while the underlying `/api/ai/assistant/*` API endpoints remain fully available:
- **Tunable parameters:** `bounding_box_mm`, `material`, `bio_pattern`, `construction_mode`, `spatial_freedom`, `bionic_flair`, `optimizer_method`, `target_safety_factor`, `gravity_g`, `dynamic_factor`, `force_n`, `live_load_mass_kg`, `snow_kpa`, `wind_kpa`, `wind_dir_deg`, `primary_load_dir`, `volume_fraction`, `cortical_shell_mm`, `trabecular_porosity`, `trabecular_scale_mm`, `mesh_quality`, `nozzle_mm`, and `flat_base_cut`.
- **Supported providers & billing tiers:**
  - `💳 Claude Code CLI (Subscription)` (`claude_cli`, default) — uses your local Claude Code CLI,
  - `💳 OpenAI Codex CLI (ChatGPT Subscription)` (`codex_cli`) — uses your ChatGPT Plus/Pro account,
  - `🖥️ Local Ollama ($0 / Offline)` (`ollama_local`) — runs locally at zero API cost,
  - `💲 Google Gemini API`, `💲 Claude Anthropic API`, `💲 OpenAI API` — paid token-based APIs,
  - `⚡ Offline Assistant (Rules / Regex)` (`heuristic_assistant`) — deterministic instant fallback with zero network or external model requirements.
- **Quick replies & applying changes:** MorfoPilot AI can present clickable quick-reply chips, execute 3D scene commands, inspect Viewport screenshots via Vision AI, and propose parameter patches — clicking **`✅ Apply parameters`** updates the Studio UI controls directly.

### Describe What You Want to Design (AI Engine)
- **AI Engine:**
  - **Antigravity IDE MCP** (`antigravity_mcp`) — dispatches tasks to the `biotopo-studio` MCP inbox so Antigravity agents design the model and inspect 3D views.
  - **Claude Code CLI** (`claude_cli`), **Local Ollama** (`ollama_local`), **Google Gemini API** (`gemini_api`), **Claude API** (`claude_api`), **OpenAI API** (`openai_api`), **Gemini CLI** (`gemini_cli`).
  - **Instant Bionic Synthesizer** (`heuristic_bionic`) — runs 100% offline and instantaneously without external LLMs.
- **AI Model, Thinking / Effort, and Honest Execution Statuses:**
  - Effort levels: `low`, `medium`, `high`, `xhigh`, `max`, plus a custom model ID field.
  - Every model option and dynamic info banner (`#aiProviderNote`, `#aiCriticNote`) surfaces the **honest server execution status**:
    - **`[IDE Hint]`** (`[Wskazówka IDE]`) — under `Antigravity IDE MCP`, the selected model name is written to `workspace/ai_inbox/active_task.json` as a preference/hint while execution uses the model currently active in Antigravity IDE (plus `pro`/`flash` subagents). To invoke that model directly from BioTop Studio, switch the engine to `OpenAI API`, `Claude API`, or `Claude Code CLI`.
    - **`[IDE Subagents]`** (`[Subagenty IDE]`) — for `auto_hybrid` under `Antigravity IDE MCP`: work is split between the active main agent and `pro` (Architect/Critic) + `flash` (Builder) subagents.
    - **`[Live API]`** (`[Aktywne API]`) — the provider API key (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) is configured and requests call the live API directly.
    - **`[No API Key]`** (`[Brak klucza API]`) — the required environment variable is missing in the server process; the warning banner names the exact missing variable.
    - **`[CLI]`** (or **`[CLI/SDK]`** / **`[CLI + API Key]`**) — executes directly via local CLI (`claude -p` or `gemini`).
    - **`[Local GPU]`** (`[Lokalny GPU]`) — runs locally via **Ollama** (`127.0.0.1:11434`) at zero API cost.
- **Sample prompts** (clickable chips): *Openwork Voronoi*, *Back Scratcher*, *Bionic House*, *Ti64 Skeleton*.
- **Reference Photos & Videos:**
  - Drag & drop images or videos, click to browse, or paste screenshots from clipboard (**`Ctrl+V`**) — max **80 MB** per file.
  - For videos, reference frames are automatically extracted for multimodal Vision models.
- **Iterative Loop (`Build → Critique → Refine`):**
  - Iteration count: `1` to `8` (default `3`).
  - *Force full N iterations* keeps refining even after baseline structural targets are met.
  - **Critic Role (Multi-Agent):** assign a separate model to evaluate the 4-view PNG renders (e.g., Antigravity Pro/Flash, Claude Opus/Sonnet/Haiku, Gemini, OpenAI, Ollama Vision, or offline Heuristic), also showing transparent execution status (`IDE Hint` / `CLI` / `Live API` / `No API Key`).
  - Live progress bar, **`⛔ Cancel`** button, and per-iteration thumbnail gallery (click any thumbnail to open the 4-view Lightbox).
- **AI Action Buttons & Variants Gallery:**
  - **`✨ New AI Project`** *(when `Antigravity IDE MCP` is selected: **`🤖 Send Task to Antigravity MCP`**)* — generates a design from scratch or writes to the MCP inbox (`workspace/ai_inbox/active_task.json`).
  - **`🔧 Refine Current`** — modifies the active model according to new instructions.
  - **`🎨 Variants A/B/C`** — opens the **Structural Variants Gallery A / B / C** modal. Clicking **`⚡ Generate 3 Variants (Fast Draft)`** generates 3 contrasting strategies (e.g., *Ribbed Monocoque*, *Geodesic Diagrid / Truss*, *Auto-Supreme 3D Hybrid*) inside an isolated batch folder (`workspace/outputs/variants/var_*/`) **without overwriting** current `STATE` or `latest_bionic.stl` (auto-rotating the last 10 batches on disk). Each variant runs its own Hex8 FEM + DfAM audit + 4-view PNG render and shows comparison metrics (`Mass`, `SF`, `Max VM`, `Overhang`, `Time`, `Cost`, `Thin %`, `Parts`). Click **`🚀 Select & run HD`** on any card to promote it to full Stage 1→4 HD with B-Rep booleans, or **`📋 Spec`** to load its spec without running HD meshing yet.
  - **`📋 Export / Import JSON`** — opens the **AI Exchange Bridge (OpenClaw / Web Chat / JSON)** modal to copy a prompt bundle, download **`📦 Download AI Bundle (.biotop-exchange.json)`**, or paste back `BionicSpec` JSON from any chat assistant.

### Exchanging Data with External AI Assistants (OpenClaw, Antigravity, Claude, Web Chat)
Beyond built-in engines, you can connect BIOTOP to external agents (such as **OpenClaw** via `integrations/openclaw/biotopo-studio/SKILL.md`, **Antigravity IDE** via `biotopo-studio` MCP, **Claude Code**, or browser chats). See the **`🤖 AI Assistants`** tab in the Documentation Center (`/help?doc=ai&lang=en` / [`AI_ASSISTANTS_GUIDE_EN.md`](AI_ASSISTANTS_GUIDE_EN.md)).

### Stage 1: Dimensions & Envelope (mm) and Presets
- **`X (mm)`**, **`Y (mm)`**, **`Z (mm)`** inputs and quick multipliers **`×0.5`**, **`×1.5`**, **`×2.0`**, **`×3.0`**.
- **`Preserve bolt hole diameters (M4–M10)`** checkbox — keeps fastener bore radii constant when scaling the envelope.
- **`📐 Apply Dimensions & Show Sketch (Stage 1)`** button.
- **9 built-in starter presets** *(8 quick buttons in the tab + `bionic_car_body` available via API/CLI/catalog and AI synthesizer)*:
  1. `bionic_chair` — Bionic Chair / Armchair (`140×128×188 mm`)
  2. `openwork_voronoi_cantilever` — Openwork Voronoi 3D Cantilever (`200 mm`)
  3. `bionic_back_scratcher` — Bionic Back Scratcher (`220 mm`)
  4. `bionic_house_1p_bath` — Bionic House 1F + Bath (3DCP Concrete, Snow & Wind, `1:50` scale)
  5. `victoria_leaf_pavilion` — SKO Botanical Column (Victoria Leaf & Tree)
  6. `femur_cantilever` — Femoral Neck Bracket (Wolff's Law)
  7. `arboreal_drone_mount` — Arboreal Drone Mount 4× M4 (PA12-CF, `6g` overload)
  8. `gyroid_aero_bridge` — Gyroid TPMS Arch Bridge (PA12 SLS)
  9. `bionic_car_body` — Monocoque Bionic Car Body (`196×92×76 mm`, 1:18 scale)

---

## 5. Tab 2: 🌍 Material & Loads

### Database of Structural, Casting, and 3D-Printing Materials
Selecting a material updates Young's modulus `E`, density, yield/tensile strength, interlayer anisotropy `z_strength_factor`, minimum feature size, and estimated cost (including structural polymers, metals, concretes, casting **gypsum**, and structural/reinforced foams):

| ID | Material | Process | E [MPa] | Strength [MPa] | Min. Feature [mm] |
| :--- | :--- | :--- | ---: | ---: | ---: |
| `pla` | PLA | FDM | 3,500 | 50 | 1.2 |
| `petg` | PETG | FDM | 2,100 | 45 | 1.2 |
| `asa` | ASA / ABS | FDM | 2,200 | 40 | 1.2 |
| `pa_cf` | PA12-CF (nylon + carbon fiber) | FDM | 7,500 | 85 | 1.6 |
| `tpu` | TPU 95A (flexible) | FDM | 26 | 8 | 1.6 |
| `resin_tough` | Tough Resin | SLA | 2,700 | 55 | 0.6 |
| `pa12_sls` | PA12 (powder) | SLS | 1,700 | 48 | 0.8 |
| `alsi10mg` | Aluminum AlSi10Mg | DMLS | 70,000 | 230 | 0.6 |
| `ti64` | Titanium Ti6Al4V | DMLS | 110,000 | 880 | 0.5 |
| `ss316l` | Stainless Steel 316L | DMLS | 193,000 | 470 | 0.5 |
| `concrete_3dp` | 3D-Printed Concrete | 3DCP | 30,000 | 3.0 *(tensile)* | 40.0 |
| `concrete` | Structural Concrete C30/37 | Formwork / Cast | 33,000 | 3.0 *(tensile)* | 15.0 |
| `reinforced_concrete` | Reinforced Concrete (C35/45 + B500) | Formwork / Precast | 36,000 | 25.0 | 35.0 |
| `gypsum` | Structural / Alpha Casting Gypsum | Formwork / Cast | 8,500 | 4.5 *(tensile)* | 6.0 |
| `geopolymer` | Geopolymer / Stabilized Clay | 3DCP | 12,000 | 1.5 *(tensile)* | 40.0 |
| `wood_composite` | Wood Composite (WPC) | FDM-LFAM | 4,000 | 25 | 6.0 |

### Gravity, Overloads, and External Loads
- **Gravity presets:** `🌍 1g` (Earth `1.0`), `🔴 Mars` (`0.38`), `🌙 Moon` (`0.165`), `🛰️ 0g` (orbit), plus `0.0–5.0 g` slider.
- **Dynamic overload factor:** `0.5–10.0×` (e.g., drone maneuvers or impact).
- **Include structural self-weight** + **Self-weight scale multiplier** (`0.5–50.0×`).
- **Payload mass (`0–200 kg`, presets `80 kg`, `110 kg`, `25 kg`, `0 kg`)** synchronized with **Working force (`0–5000 N`)** and gravity scaling (`F = m · g`).
- **Primary load direction:** `Auto (AI / preset)`, axial directions (`-Z`, `+Z`, `+X`, `-X`, `+Y`, `-Y`), `45° Diagonal`, or **`🎯 Custom Vector [dx, dy, dz]`**.
- **Environmental loads (architecture):** Snow `[kPa]` (`0–5.0`), Wind `[kPa]` (`0–3.0`), Wind azimuth (`0°–360°`).

---

## 6. Tab 3: 🧬 Bionics & Mesh

- **Topology Optimization Law (`optimizer.method`):**
  - `auto_supreme` — FEM Auto-Fusion (adaptive combination of all 4 laws).
  - `hybrid_mix` — custom blend of checked FEM laws.
  - `simp` — classical compliance minimization (SIMP / OC).
  - `stress_constrained` — Von Mises stress-constrained optimization (`≤ σ_allow`).
  - `bone_remodeling` — Wolff's Law (bone remodeling driven by strain energy density).
  - `sko_tree` — Mattheck's SKO method (Soft Kill Option): it imitates the remodelling of bone, material disappears where it hardly works. The growth of trees is described by another of his methods, CAO.
  - `force_form` — **form from forces**: one solid part in the box, the stiffest for its mass. Every force counts on its own and the worst one leads. The zones `anchor` (supports) and `load` (forces) are enough, with `keep_out` and `solid_body` when needed; no strokes. A support of the shape `box` is a wall the form may hold on to wherever it likes; a `cylinder` is a foot or the eye of a screw. `volume_fraction` means here the volume of the part to the volume of the box and may be small (from 0.01), `filter_radius_mm` is the smallest thickness, and `mesh_quality` sets the grid and the time. Patterns, a hollow inside, formwork, snow and wind do not shape the part; the program says so, and the check of the finished body computes snow and wind. Handles, sockets and feet grow with the form: a zone says where something must be, not which block it is. Exact are the holes, the flat seat of the washer at every hole and the sole of a foot on its support. When a part must have exactly the given shape because it fits something, set `preserve_exact_thickness` in the zone: the program will not change it and will say that its edges stayed sharp.
- **Target strength (`min. SF`):** `1.0–6.0×` slider (live display of allowable stress `σ_allow` and active **`stress_constraint_active`** status when stress-constrained SIMP/SKO capping is engaged).
- **Optimizer Mirror Symmetry (`optimizer.symmetry`):** optionally enforces mirror symmetry on density and sensitivity fields across one or more axes (e.g., `["x"]`, `["y"]`, `["z"]`) during FEM optimization so symmetric brackets, canopies, or hubs evolve strictly balanced load paths.
- **Two-Material Skin+Core Voxel FEM & Composite Mass (`final_check`):**
  - When a separate `core_fill_material` (e.g., structural PU foam, syntactic foam, or cast composite core) is paired with an outer structural skin, the **Final-Body Check (`final_check`)** runs a connected-component flood fill on the finished voxel body to separate the **continuous outer skin** (`skin_elements`) from **enclosed core pockets** (`core_elements`, `enclosed_cavity_volume_cm3`), assigning distinct Young's modulus, allowable stress, and density (scaled by `foam_fiber_reinforcement`) to each region (`composite_fem_mode = "two_material_skin_core"`).
  - If `internal_core_mode == "monolithic_solid"` or zero enclosed cavities exist, `final_check` cleanly falls back to pure-skin FEM (`skin_only_no_cavities`) using the primary skin material properties.
  - Non-foam core materials and solid/cast pockets retain their intended solid/cast pocket architecture rather than forcing `structural_foam`.
- **Bionic geometry parameters (synchronized with Tab 1):**
  - *Construction Type* (12 modes + **`☑️ Mix structural forms`** checkboxes), *3D Spatial Freedom* (`0%–100%`), and *Bionic Expression / AI Flair* (`0%–100%`, `rngBionicFlair`).
  - *Target Volume Fraction* (`0.14–0.75` on slider; schema allows `0.05–0.9`).
  - *Shell / Strut Thickness* (`0.8–5.0 mm` on slider).
  - *Relief Depth / Porosity* (`0–75%`).
  - *Cell / Rib Spacing* (`4.5–18.0 mm`).
  - *Bounding Box Hard Clip (`clip_to_bounding_box`)* — clips the final SDF geometry strictly to `bounding_box_mm`.
- **Mesh Quality (Stage 3):**
  - `draft` — `⚡ Draft / Fast (380k voxels)`
  - `standard` — `⚖️ Standard (1.1M voxels)`
  - `high` — `💎 High Quality HD (2.3M voxels)`
  - `ultra` — `🔬 Ultra HD / Fine Detail (3.8M voxels)`
- **Hardware Profile:** `Fast Preview`, `Optimal RTX 3060 / 26GB RAM`, `HD Workstation`.
- **Exact B-Rep CAD Booleans (`manifold3d`)** — crisp bolt holes, sockets, and flat datum faces.
- **Flat 3D-Print Base (`Z = Zmin`)** — trims the bottom for flat bed adhesion.
- **🧪 Formwork & Casting Shells (`Formwork`)** — switches from a solid print to a **pourable formwork shell or casting mold** for liquid/composite fills:
  - **Modes (`mode`):** `stay_in_place` (permanent outer composite skin), `peel_away` (sacrificial shell with external V-groove break-away seam), `removable_mold` (2-part split mold with alignment keys and `.ZIP` export), and **`open_top`** (single-piece open-top casting mold exporting `open_top_mold.stl` inside the `.ZIP` bundle).
  - **Demolding Undercut & Draft Report:** automatically analyzes surface normals against the mold pull direction (`pour_axis` or split parting normal), reporting **`undercut_area_cm2`**, **`undercut_pct`**, **`max_undercut_angle_deg`**, **`required_draft_deg`**, and a clear demolding verdict (reusable mold vs required draft angle vs sacrificial/lost mold).
  - **Rheology-Safe Port Sizing (`auto_adjust_ports_for_flow`):** enabled by default; automatically widens pour sprues and air bleed vents to the fill material's rheology minimum whenever `flowability_ok` would otherwise fail.
  - **10 fill materials (`fill_material`):** rigid/structural PU foams (modeling 60–120 kPa foaming pressure), 2K epoxy/PU/polyester resins, SCC concrete / UHPC 140 MPa / geopolymer, polymer gypsum (Jesmonite), and Shore 40A silicone.
  - **9 reinforcement options (`reinforcement` + `reinforcement_pct`):** chopped carbon, glass, basalt, aramid (Kevlar), and steel microfibers, plus continuous CFRP / GFRP / B500 steel rods (automatically cutting through-channels along primary load paths).
  - **Ports & stiffening:** selectable pour direction (`+Z..-Y`), conical pour funnel collar, air bleed vents at high pockets, internal grip/anti-bulge ties, and composite FEM coupling.
- **Quick actions at bottom of card:** **`✨ Solid Only (Stage 3)`** (reuses cached FEM results) and **`🔄 Full FEM → STL`**.

---

## 7. Conceptual Origin (`QuantumIdea.pl` & `QuantumIdea.tech`), 💡 Idea & Patterns Tab, Neural Exploration & GA

### Conceptual Origin — From 3D Printing to Creating (`QuantumIdea.pl` & `QuantumIdea.tech`)
**BIOTOP (BioTop Studio — Organic Creation)** brings to life the long-term vision published on **[QuantumIdea.pl](https://quantumidea.pl)** and **[QuantumIdea.tech](https://quantumidea.tech)** — elevating manufacturing to a higher level of abstraction, moving away from manual CAD drafting and conventional 3D printing toward autonomous **creating** of structures derived from physics, function, and nature:

- 📜 [**“Ewolucja druku 3D: Stwarzarka — kolejny poziom abstrakcji procesu produkcji”** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) — the *Stwarzarka* ("Creator") concept, where the designer defines intent, loads, and constraints while the system synthesizes an optimal manufacturable form.
- 🌱 [**“Dlaczego zacząłem?” — Natural Topology** (QuantumIdea.pl, 2020)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) — the origin of searching for natural topologies and breaking free from orthogonal legacy CAD habits.
- 🚀 [**“Creating Instead of 3D Printing”** (QuantumIdea.tech)](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/) — the modern articulation of the *Zero-Bias* paradigm: designing from first principles of physics and bionics rather than printing pre-conceived shapes.

### 💡 Idea & Patterns Tab (*Idea & Wzorce*)
The **💡 Idea & Patterns** tab brings together the *Zero-Bias* philosophy (*Stwarzarka*), nature-inspired structural patterns, and exploratory search controls for the solver — enabling engineers to move deliberately from predictable local optima toward novel, non-obvious topological families.

### Neural Exploration Parameters (SGLD, Cosine Annealing, Spatial Dropout, Seed)
To prevent the FEM topology optimizer from getting trapped in symmetrical or conventional local minima, the engine supports controlled exploratory perturbations inspired by deep learning (**SGLD — *Stochastic Gradient Langevin Dynamics***):

- **SGLD (Exploratory Perturbation):** injects calibrated stochastic noise into density and sensitivity updates during optimization iterations, helping the solver cross energy barriers and discover alternative load paths.
- **Cosine Annealing:** smoothly decays perturbation amplitude along a cosine schedule across iterations — encouraging broad exploration of bold arches and branches early on, then settling cleanly to zero for crisp structural convergence.
- **Spatial Dropout:** stochastically masks spatial sub-regions during exploratory steps, forcing the structure to grow redundant, multi-path load-bearing bridges and trabecular networks instead of relying on a single obvious strut.
- **Seed:** integer random seed controlling the pseudo-random sequence — keeping the same `Seed` guarantees **100% reproducible** engineering runs, while changing the `Seed` generates fresh morphological variants under identical boundary conditions.

### Genetic Algorithm (GA)
Alongside gradient-based optimization and SGLD perturbations, the **Genetic Algorithm (GA)** performs evolutionary search over candidate structural genotypes (evaluated via **Hex8 FEM** and **DfAM** metrics, using selection, crossover, and mutation). This makes it possible to combine strengths across bionic families and uncover globally superior structural architectures where a single deterministic run would stall in a local optimum.

---

## 8. Central 3D Viewport and Inspection Tools

### Mouse Navigation (OrbitControls)
- **Left mouse button + drag:** orbit camera around the model.
- **Scroll wheel:** zoom in and out.
- **Right mouse button + drag** (or `Shift` + left drag): pan view.

### Toolbar Above the 3D Viewport
- **Material rendering modes:**
  - **`🔥 FEM Stress Map`** — colors the mesh by Von Mises stress (`0 MPa` → `Max`, matching the bottom-right legend).
  - **`🎨 Material`** — appearance matching the selected material (e.g., PLA, carbon PA12-CF, titanium, concrete).
  - **`🦴 Bone`** — clean structural view inspired by trabecular bone.
  - **`🕸️ Wireframe`** — triangle mesh density view.
- **Overlay toggles:**
  - **`🎯 Zones`** — toggles boundary zone markers:
    - green = Anchor / Support (`anchor`),
    - cyan = Ground Contact (`ground_contact`),
    - orange = External Load (`load`).
  - **`🖨️ 3D Bed`** — displays the build volume outline of the selected 3D printer.
  - **`🧩 Exploded`** — separates split parts from Stage 4 to inspect cut planes and dowel pins.
  - **`🎥 Center`** — fits the camera to the entire model.
- **Cross-Section Tool (`Section`):** choose an axis (`Horizontal Z`, `Vertical Y`, `Vertical X`) and drag the slider or click **`✂️ Half-View`** to inspect internal structures (e.g., gyroid, trabecular bone, or hollow shell).

---

## 9. Right Analytics Panel (FEM, DfAM, Print Bed, Zones)

1. **Program Activity (Live):** current job status, recent messages, and event log.
2. **3D FEM Strength:**
   - **`SF = ...`** badge (green when target safety factor is met), **`stress_constraint_active`** status, and accurate structural self-weight (**`self_weight_mass_kg`** & self-weight force `[N]`).
   - Cards: **Von Mises Stress [MPa]**, **Material Allowable [MPa]**, **Max Deflection [mm]**, **Strain Energy [mJ]**.
   - **Design vs. Passive Volume Fraction:** distinguishes achieved density in the optimizable design domain (`volume_fraction_design_achieved`) from total volume fraction including passive solid mounts (`volume_fraction_total_achieved` and `passive_solid_fraction`).
   - **Thin-Member Coarse-FEM Reliability Warning:** if struts or plates span fewer than **`3` FEM elements** across thickness (`min_member_thickness_mm < 3 × elem_mm`), Studio warns that coarse-grid `SF` is optimistic and recommends running **`final_check`** (Final-Body Check).
   - FEM grid resolution, iteration count, STL triangle count, and compute time.
   - **“Holds” covers every load of the project.** When no computed load case has some load whole, the verdict is “Undecided” and gives its name and size. The button **Check the left-out load too** adds cases: what lies there all the time (books, snow) together with the present ones, a weight that acts instead of others on its own. The present cases stay.
   - **A force of the list without a place in the project** stops “Holds” too. Click **Put it on top and check**, say in a correction where it acts, or **Leave this force out**. A force you switched off stops nothing.
   - **The size counts, too.** When the list says 500 kg and 2 kg were computed, the verdict is “Undecided: 500 kg on the list, 2 kg computed”. The same when a force was computed in another direction, or a push “from every side” only from some sides. **Set the force as on the list and check** corrects the project, **Correct the list to what was computed** corrects the list. Rounding up to about 10% does not stop the verdict, and neither does a larger force; the card then shows both numbers.
   - **The own weight counts, too.** When it is switched off and is over 5% of the computed forces, the verdict is “Undecided: the own weight was not computed” and says how much the thing weighs. **Add the own weight** corrects it. A smaller one gets a small remark.
   - **Feet without screws.** When the legs push the feet outwards harder than friction holds, the program computes the thing once more with feet that may slide. If a tie or stiff joints take this push, the notice says that no screws are needed. If not, it says how much of the safety factor is lost and how far the feet move apart.
   - **Program notes after the check** also say what the result leaves out: that only the full load was computed and not half of it (button **Check half of the load too**), that nobody pushed the thing from the side (you may change the proposed force and click **Check a push from the side too**; the cases computed so far stay), that a weight is to stay for months, and that a roof, shell or wall has a hole that is not in the design.
   - **🦶 Ground Contact** section (shown for furniture and objects with `ground_contact` zones): contact area, peak pressure, load balance across feet, and uplift warning if any.
3. **3D Printing (DfAM):**
   - **`Manifold OK`** badge (`is_watertight == true` indicates a watertight mesh ready for slicing).
   - Mass reduction vs. solid envelope, part mass [g] (**composite skin + enclosed cavity core mass** and cost when `core_fill_material` is active and not `monolithic_solid`), volume [cm³], estimated material cost [PLN].
   - **Multi-Criteria Print Orientation:** evaluates 6 orientations (`Z Standard`, **`Z (Upside-Down -Z)`**, `+Y`, `-Y`, `+X`, `-X`) using overhang area %, estimated support volume [cm³], Z height, **tipping/stability ratio** (`height_mm / base_min_span_mm`, penalized above `3.5`), and **bed contact area** (`bed_contact_area_mm2`), and reports exact **support mark locations** (`support_marks_location`).
   - **3D Voxel EDT Wall Thickness Audit (`Walls (Nozzle):`):** direct 3D Euclidean Distance Transform (`distance_transform_edt`) measurement of minimum medial wall/strut thickness (5th percentile, median, and `thin_wall_pct %`) on the voxel field before Marching Cubes, checked against the selected FDM nozzle and material threshold (also fed into the AI Critic).
4. **Print Bed & Splitting (Stage 4):**
   - 7 built-in printer profiles:
     - `creality_k1` (`220×220×250 mm`), `creality_k1_max` (`300×300×300 mm`),
     - `bambu_x1c` (`256×256×256 mm`), `bambu_a1_mini` (`180×180×180 mm`),
     - `prusa_mk4` (`250×210×220 mm`), `voron_300` (`300×300×340 mm`),
     - `prusa_xl` (`360×360×360 mm`),
     - plus **`Custom bed size...`** (manual `Bed X / Y / Z`).
   - **FDM Nozzle Selector (`nozzle_mm`):** `0.25`, `0.40`, `0.60`, `0.80 mm` — sets the hard DfAM minimum wall-thickness audit target.
   - **Automatic Bed Fit & Rotation:** tests Z-axis rotation from `0°` to `90°` (including diagonal placement such as **`Fits (rot 45°)`**) as well as 90° X/Y lay-flat orientations + Z rotation, and rotates the 3D printer bed wireframe (**`🖨️ 3D Bed`**) in the viewport to match the recommended placement.
   - **Bionic & User-Defined Plane Splitter (`manifold3d`):** split parts automatically when exceeding the bed, **or force a custom plane split even when the part already fits on the build plate** using:
     - **Axis + Offset Cut (`custom_cut_axis` + `custom_cut_offset_mm`):** slice along `X`, `Y`, or `Z` at a chosen millimeter offset.
     - **3-Point Arbitrary Plane (`custom_cut_points`):** define any tilted cut plane using three 3D coordinates `[[x1,y1,z1], [x2,y2,z2], [x3,y3,z3]]`.
     - **Auto Lay-Flat (`auto_lay_flat`):** automatically orients split halves flat on their cut face for support-free printing.
     - **Joining the parts (1.6):** the program cuts and joins **every branch on its own**, away from forks and stress peaks.
       - `Auto` (default): picks a joint for every place and says why in one sentence. Branches get a seam that grows from them: a bud, a liana, a calyx or a shell suture. One common wave runs through openwork and thin walls. A tube gets a crown and stays open inside.
       - `I choose`: one joint everywhere. Where it does not fit, the program says why and proposes another; nothing is swapped without your consent.
       - `Mix`: mark a few joints, the program shares them out over the seams. One seam has one joint.
       - `One style for the whole body`: the split of 1.5, good for straight beams, arches with a keystone and formwork. When a part would be larger than the bed, more than 5% of material would be added or the parts could not be put together, the program refuses and says why.
       - After the split the list of parts is followed by the **seams with reasons** and the **order of assembly**, checked for collisions. This is a check of geometry, not of strength.
       - The bar under the scene changes the view: **`Parts`** (moved apart), **`Plates`** (the parts as they go to print, plate by plate), **`Assembly`** (slider, next, back, play; one sentence for every step) and **`Whole model`**. Steps appear only when the program has an order checked for collisions; otherwise it says what is missing.
       - **Click a part** in the scene or on the list to see its number, size, plate, neighbours, joint and the reason for it.
       - **`Stresses`** show the stresses of the whole, undivided body on the parts. The joints are not calculated.
     - **Joints (`split_style`):**
       - **grow from the form** (the seam is one surface, no lock is glued on):
         - `grown_bud` (twisted bud, from 10 mm): twisted petals, turn right by about 1/3 of a turn; it hooks when pulled. When several legs stand round one axis, the program turns them in together with one short move (about 30°);
         - `grown_liana` (liana, from 10 mm): two long twisted petals, turned in the same way;
         - `grown_calyx` (Calyx; a branch, a leg or a beam: a round rod from 14 mm, another solid section from 9 mm): push until the second click. After the first one it can still be taken apart, after the second one it holds for good. The sepals hold the branch, so it is thicker there. Do not stand on a branch joined like this. The program shapes the petals for the section. Round branches of about 19–27 mm were printed; other shapes are calculated, so print a sample of the seam alone first. At the seam the program says how hard and with what to push. It clicks on branches, legs and thicker beams. Thin boards and plates usually end up glued; at every seam the program says why. In a tube from 20 mm with a wall from 2 mm it is a crown, glued too;
         - `grown_smooth` (smooth calyx, from 13 mm, a round rod from 18 mm): the same wedge, no step on the skin, one line stays. Push until the second click too: after the first one it can still be taken apart, after the second one it holds for good;
         - `grown_suture` (shell suture, struts from 12 mm, plates from 6 mm): slides in from the side until it stops; it hooks. A wide place gets a few large, uneven lobes: larger where the wall is thicker and pulled, calmer where the parts are pressed together;
       - **classic, plain locks** (only when you choose them): `tapered_dovetail` (from 16 mm), `branch_bayonet` (struts from 10 mm), `locking_suture` (walls from 4 mm).;
       - **for pressed places and plates, glued:** `voussoir_wedge` (wedge, also a classic), `osteomorphic_tia` (osteomorphic interlock);
       - **line the parts up, glue holds them:**
       - `bio_wave_2d` (`Bionic wave`, the API default without `split_mode`: one wave through the whole cut, support-free 2.5D wave keeping build-plate contact 100% flat),
       - `organic_dovetail` (`Rounded teeth`: they line the parts up; despite the API name they have no undercut and do not hook),
       - `cranial_suture` (`3D cranial wave`: lines the parts up in two directions, no undercut),
       - `scarf_wave` (`Slanted wavy seam`: larger glued area; the angle depends on thickness: about 34° at 10 mm, 13° at 30 mm, 4° at 100 mm),
       - `flat` (`➖ Flat CAD Cut`: classic planar cut).
     - **`Point at a branch to cut`:** click a branch of the model and the program cuts exactly across it, slanted ones too. Every place can have its own joint, gap and way in. The program then makes no other cuts. A branch held by the model at both ends needs two places.
     - **`A swelling at the seam`:** off by default. The branch gets thicker at the seam, like the end of a bone; the program says how much material was added.
     - **A project remembers its split:** joints, gaps, places and ways in. The parts are not saved; open the project, press “Split” and the program calculates them again.
     - **`Look of the seams`:** visible (the default) or hidden. In a hidden seam the petals of a bud, a liana or a calyx stay inside and one calm line shows outside. It hooks less then. The look can also be set for one branch you point at. A thin branch (below about 14 mm with a 0.4 mm nozzle), a shell suture, a crown, a wave and a plain cut stay visible, and the program says why.
     - **Glue:** the joint lines the parts up and makes assembly easier, glue binds them. Glue every joint over its whole face. Dry assembly is for a trial fit or for light things.
     - **A thin neck beside a joint:** where a branch narrows sharply just past a seam, the program says where, how thin it is and how thick it should be. Only then it advises how many outlines to print, or solid infill in that place. It never thickens anything by itself.
     - **Edges on the bed:** edges of seams that lie on the bed in print get a 0.4 mm bevel. Still, remove what is left of the brim before assembly.
     - **`A middle like in a bone`:** off by default. The program makes an openwork middle in the parts: dense where the forces are large, sparser where they are small, full at joints, screws and in thin necks. It also works without a split when the model fits the bed. The slider `lighter / stronger` is enough; the thickness of the skin, the hollow share and the size of the pores are under `More`. The part is lighter than a full one but takes longer to print: usually 30–55% longer in slicing trials.
       - **Print with 100% infill**, lying as in the file. The hollows are already in the body. A slicer with a sparser infill would also leave empty what has to be full; in the test print the neck in which the slicer had put nothing was the one that broke.
       - Run the check of the finished body first. When the grid of the calculation is too coarse for a part, or there is none, the density comes from the shape alone and the result says so.
       - Printing with filament: the hollows are closed, which does no harm. For a resin or powder printer the program makes drain holes and larger pores.
       - The result gives the mass next to the mass of a full part. Small and thin parts stay full, with the reason. Nobody has tested the strength of such a middle yet.
     - **What is not known:** one small sample has been printed (bud, liana, calyx and shell suture, PLA, seams of about 10 mm). Crowns, waves, hidden seams and large joints have not, and the program does not calculate the strength of joints. Try them dry first.
     - **`The program picks the gap in the seams`** (on by default): 0.10 mm in a bud, liana, calyx, crown and shell suture, 0.20 mm in a wave and a plain cut. A printer calibration comes before that, and your own number before everything: untick the box and set the `Seam mounting clearance` slider (`0.00–0.50 mm`, `seam_clearance_mm`). The 0.10 comes from one PLA test print with seams of about 10 mm. For another printer, another material or much larger seams, print a small sample first. “One style for the whole body” uses 0.20 mm.
     - **`🎯 Avoid FEM stress peaks (Stress-Guided Cut)`** (`stress_guided`, enabled by default): scans a bed-safe `±16%` window around each nominal cut plane using Von Mises stress from `latest_stress.ply` so seams avoid high-stress zones.
     - **`Dowel pin sockets Ø4.2 mm on split`:** uses 2D cross-section EDT to place `Ø4.2 mm` alignment sockets for standard 4 mm rods/filament.
   - Click **`✂️ Split to Fit Bed (Stage 4)`**, then use **`📦 Download the package: parts, plates, guide`** or individual part STL links. The package holds the parts as STL where they belong in the model, plates ready to slice (`plates/*.3mf`), the manifest and an assembly guide in Polish and English with a picture of every step. The guide is a single HTML file that prints without a network.
5. **🧪 Formwork & Dosing (when Formwork is active):** reports calculated fill volume (ml / cm³), exact matrix + fiber mass dosing (g), total cost (PLN), peak hydrostatic/foaming pressure (kPa), thermal exotherm vs shell HDT check, **demolding undercut & draft angle report** (`undercut_area_cm2`, `required_draft_deg`), automatic rheology-safe port widening notes, step-by-step casting instructions, and **`📦 Download 2-Part Mold (ZIP)`** / **`open_top_mold.stl`** export.
6. **Mass in Other Materials:** quick weight comparison for the same geometry across materials in the database.
7. **Boundary Zones & Features:** clear listing of all anchors, ground contacts, loads, `keep_out` regions, and organic strokes.

---

## 10. Saving Projects, Export, and FreeCAD / Blender Integration

- **Project Manager (`📁 Projects`):**
  - **Server storage:** enter a name and click **`💾 Save Current`** — saves to `workspace/outputs/projects/<id>.biotop.json` and lists it for reopening or deletion.
  - **Local export / import:** download `.biotop.json` to disk or load a saved `.json`/`.biotop.json` file.
- **A body from a file (v1.6):** `📁 Projects` → **`📥 Import a body (STL, OBJ, GLB, 3MF)`**. Choose the units (the program does not guess them), the scale and the material. The card **Body from a file** on the right then lets you:
  - read what the program did with the file, its size, mass and number of pieces;
  - set supports (`Under both ends`, `Whole underside`, by ranges in mm or with `📍 3D click`), forces and loads on the top (kPa, also permanent ones);
  - press **`🧪 Check the body`**: the same check and verdict as for bodies made here. Stress colours, the split view and force lines then come from this very check, and the legend says so.
  - Tools that need generator data (growth timeline, variants, resizing) are greyed out with the reason in their tooltip. A second file with separate elements enables the exploded view.
  - The project keeps the body and its last check, so it reopens with its colours.
- **Header 3D Downloads & Preview Renders:**
  - **`⬇️ STL (3D Print)`** — primary mesh for slicers (Cura, OrcaSlicer, PrusaSlicer, Bambu Studio).
  - **`⬇️ STEP (Sockets)`** — CAD interface export via FreeCAD bridge.
  - **`🎨 PLY (Stress)`** — vertex-colored mesh of Von Mises stress distribution.
  - **`skeleton.json` (`GET /api/download/skeleton_json`)** — exports a `biotopo.skeleton.v1` JSON graph with sampled structural curves and clustered nodes for parametric CAD / Rhino / Grasshopper / Blender workflows.
  - **High-Res Preview Renders (`/api/preview_render`):** supports both the classic 4-view sheet and `1920×1080+` single-view renders (`iso`, `top`, `front`, `side`, `bottom`, `custom`) with optional transparent background (`transparent_bg=true`), camera azimuth/elevation, stress map toggle, and axes/title controls.
- **FreeCAD 1.1 & Blender 4.2 (and STEP Availability Indicator):**
  - When FreeCAD 1.1 is not installed on the server (`tools.freecad_available === false`), Studio clearly marks **`⚙️ FreeCAD 1.1`** and **`.STEP`** download items in the header menu with a **`(no FreeCAD)`** indicator, disables accidental download clicks, and displays an explanatory warning toast instead of failing silently.
  - When available, clicking **`⚙️ FreeCAD 1.1`** generates `.FCStd` and `_interfaces.step` and opens them in FreeCAD (also installs `BioTopo_Studio.FCMacro` into `~/.local/share/FreeCAD/Macro/`).
  - Clicking **`🎨 Blender 4.2`** builds a `.blend` scene and opens it in Blender (with an embedded add-on for live sync with `http://127.0.0.1:8080`).

---

## 11. Practical Step-by-Step Workflows

### Workflow A: Quick Custom-Sized Bracket with Bolt Holes
1. Enable **`Step-by-Step Mode`** on the top bar.
2. In **✨ AI Designer**, click the **`🦴 Femoral Neck Bracket`** preset — the pipeline stops at Stage 1.
3. Under **Stage 1: Dimensions & Envelope**, enter e.g. `X=160`, `Y=44`, `Z=85`, keep **`Preserve bolt hole diameters (M4–M10)`** checked, and click **`📐 Apply Dimensions & Show Sketch (Stage 1)`**.
4. Switch to **🌍 Material & Loads**, choose e.g. `PA12-CF`, and set the working force.
5. Click **`⚡ Auto 1→4`**, inspect the **FEM Stress Map**, and download **`⬇️ STL (3D Print)`**.

### Workflow B: Designing a New Object with AI and Reference Images
1. In **✨ AI Designer**, pick a **Bionic Character** (e.g., *Voronoi 3D*) and **Construction Form** (e.g., *Openwork / Open Lattice*) first.
2. Select an AI engine (e.g., `Antigravity IDE MCP`, `Claude Code CLI`, `Local Ollama`, or `Instant Bionic Synthesizer`).
3. Drag & drop a sketch/photo onto the reference zone or paste via `Ctrl+V`.
4. Enter a prompt, set `3` loop iterations and a Critic role, and click **`✨ New AI Design`** (or **`🤖 Send New to Antigravity`** for `Antigravity IDE MCP`).
5. When finished, inspect the iteration thumbnails and check **`✂️ Half-View`** in the 3D viewport.

### Workflow C: Printing a Large Model on a Small Printer (e.g., 360 mm on a 220×220 mm Bed)
1. Compute the model up to Stage 3 and check the **`Walls (Nozzle)`** audit in **3D Printing (DfAM)** for your chosen nozzle (e.g., `0.40 mm`).
2. In the right **Print Bed & Splitting (Stage 4)** panel, select e.g. `Creality K1 (220×220×250)`. If the part fits diagonally, the badge shows **`Fits (rot 45°)`** and the 3D bed wireframe rotates to match.
3. If splitting is needed, choose a seam style (e.g., default **`🌊 Bionic Wave 2D`** without seam supports or **`🧩 Organic Dovetail`**), leave **The program picks the gap in the seams** on, keep **`🎯 Avoid FEM stress peaks (Stress-Guided Cut)`** and **`Dowel pin sockets Ø4.2 mm on split`** checked, and click **`✂️ Split to Fit Bed (Stage 4)`**.
4. Toggle **`🧩 Exploded`** on the 3D toolbar to inspect the cuts, then click **`📦 Download the package: parts, plates, guide`**.

### Workflow D: Lost Composite Formwork or 2-Part / Open-Top Mold for UHPC Concrete & Gypsum
1. Select the **`🧪 Formwork CF + Epoxy Beam`** preset or enable **`🧪 Formwork & Casting (Formwork)`** in **🧬 Bionics & Mesh**.
2. Choose a mode (`stay_in_place` permanent shell, `peel_away` break-away shell, `removable_mold` 2-part mold, or **`open_top`** single-piece open-top mold), fill material (e.g., epoxy resin, PU foam, structural `gypsum`, or UHPC concrete), and reinforcement (e.g., `12%` chopped carbon fiber + `Ø6 mm` CFRP rod channels).
3. Run up to Stage 3 and check the **🧪 Formwork & Dosing** card on the right for exact matrix/fiber grams, peak pouring pressure, **demolding undercut & draft angle verdict**, automatic rheology-safe port widening (`auto_adjust_ports_for_flow`), and thermal HDT warnings (switch shell material from PLA to PETG/ASA/PA-CF if exothermic heat exceeds HDT).
4. In `removable_mold` or `open_top` mode, click **`📦 Download Mold (ZIP)`** to get `mold_half_A.stl` / `mold_half_B.stl` (or `open_top_mold.stl`), `cast_part_reference.stl`, and pouring instructions.

### Workflow E: Architectural Roof Canopy, Scale-Model (`makieta`) & Skylights
1. **Generate Equilibrium Tree Supports (optional):** Call `POST /api/architectural/tree_support` (or configure `plate` + `spine` strokes) to synthesize a 3D graphic-statics arboreal roof + branching trunk system with `flat_top: true` roof plates (flat upper plane without capsule waviness or rib blend bulge) and `surface_pressure_kpa` roof pressure (distributed surface loading without solid load boss blocks).
2. **Scale-Model Auto-Thickening (`scale_model_mode`):** Enable `bionic.scale_model_mode = true` when printing a scaled architectural model (`makieta`) so thin ribs or shells below the FDM nozzle minimum are automatically thickened for printability while emitting a **1:1 full-scale thickness delta report** (`delta_full_scale_mm` / `delta_full_scale_m`). Enable `bionic.clip_to_bounding_box = true` if the canopy must stay strictly inside `bounding_box_mm`.
3. **Top-Down Plate Stress Map & Skylight Cutouts:** Run Stage 3 FEM + Mesh, then inspect the top-down plate stress map via `GET/POST /api/plate_stress_map` (`latest_plate_stress_top.png` + `latest_plate_stress_grid.json`). To punch structural skylights into low-stress roof bays, set `fenestration_max_area_pct` (e.g., `25%`) and optional `fenestration_stress_threshold_mpa` with `cut_skylights: true, recalculate: true`.
4. **Export Curves & Publication Renders:** Download **`skeleton.json`** (`GET /api/download/skeleton_json`) for the sampled curve/node graph, and generate `1920×1080+` transparent single-view renders via `/api/preview_render` (`view="iso"`, `transparent_bg=true`, `width=1920`, `height=1080`).

---

## 12. Troubleshooting (FAQ)

- **`http://127.0.0.1:8080` does not load:**
  Run `python3 start.py --doctor` in terminal and inspect `workspace/biotop.log`. Restart with `python3 start.py` if needed.
- **Stage 3 takes a long time:**
  In **🧬 Bionics & Mesh**, switch *Mesh Quality* to **`draft` (Fast)** while iterating, and switch to **`high`** or **`ultra`** only for the final STL export.
- **Missing or failing `STEP` / `FreeCAD` / `Blender` export:**
  Ensure `freecad` / `freecadcmd` and `blender` binaries are installed and available in `PATH` or `~/.local/bin`.
- **Model has multiple disconnected components (`connected_components > 1`) or watertightness warning:**
  Increase `volume_fraction` or `organic_blend_radius`, or switch construction mode to `solid_shell`.
- **Selected AI engine shows as unavailable:**
  Verify that local Ollama (`127.0.0.1:11434`) is running, `claude` is in `~/.local/bin`, or `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` env vars are set. In offline mode, **Instant Bionic Synthesizer (`heuristic_bionic`)** and **Offline Parameter Assistant (`heuristic_assistant`)** always work.

---

> See also: [API Client & External Interfaces Guide (EN)](API_CLIENT_GUIDE_EN.md) | [AI Assistants & OpenClaw Guide (EN)](AI_ASSISTANTS_GUIDE_EN.md) | [Instrukcja Użytkownika (PL)](INSTRUKCJA_UZYTKOWNIKA.md) | [Interactive Swagger API (`/docs`)](/docs)
