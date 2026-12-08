# Project Soul — BioTop Studio (Organic Creation)

> **Core Motto:** **Prelude to future technologies (zero manufacturing constraints)**

---

## 1. Why BioTop Studio Exists

Traditional CAD trains engineers to design around the limits of yesterday's and today's machines: flat plates for milling, solid blocks out of habit, symmetry just for easy drafting, and thick walls sized for an extrusion nozzle.

**BioTop Studio** (growing out of the **Stwarzarka / Creating Instead of 3D Printing** vision published at [QuantumIdea.pl](https://quantumidea.pl) and [QuantumIdea.tech](https://quantumidea.tech)) flips that order using **First-Principles (Zero-Bias)** design:

1. First we investigate **pure physics** — forces, stresses, buckling, resonance, and the natural morphology of mathematically and bionically optimal structures.
2. Only in a separate, explicit demonstrator mode do we ask: *"how much of this ideal form can we fabricate with today's 3D printing or formwork?"*.

---

## 2. Two Strictly Separated Worlds (`design_scope`)

### 🌌 Conceptual Mode (`design_scope = "conceptual"`) — *Prelude to Future Technologies*

> **Prelude to future technologies (zero manufacturing constraints).**

In conceptual mode we **reject all constraints of today's manufacturing technologies**:
- there are no printer build-plate limits, FDM nozzle diameters, minimum printable wall checks, overhang angles, or trapped-powder/resin drainage rules,
- we are not restricted by CNC access, casting draft angles, undercuts, or formwork assembly.

**How do we design the interior of an object in this mode?**
- **Internal structures instead of needless monoliths:** just like in bones and living organisms, loads are carried by intelligent internal architecture (cortical shell + Wolff trabeculae, TPMS minimal surfaces, pneumatic avian septa, or continuous density gradients). Producing such forms at macro and micro scales may require fabrication technologies that do not exist yet — and that is precisely why this mode is a **prelude to future technologies**.
- **Hollow shell / tube (`hollow_shell`):** a first-class structural option where matter lives strictly on the outer surface (like a tube or thin shell — e.g. a future wave/field-forming process shaping sheet metal or membranes without seams or molds).
- **Solid monolith on user request (`monolithic_solid`):** when the user explicitly requests a solid material (concrete, reinforced concrete, metal, stone), they get a solid cross-section — yet **still without production barriers in conceptual mode** (we do not restrict ourselves with problems like *"how to build the formwork"* or how to unmold a part). For reinforced concrete, 3D reinforcement can follow Wolff tensile trajectories freely.

### 🖨️ 3D Print / Formwork Mode (`design_scope = "print_3d"`) — *Today's Demonstrator (Production Realities)*

This is the **only mode** that adheres to currently available manufacturing methods and physical constraints:
- printer profiles and bed dimensions (`printer_bed_mm`), nozzle diameter (`nozzle_mm`), strict 3D EDT wall-thickness audits, overhang checks, and bed splitting with bionic seams,
- explicit fabrication strategies available today:
  - `solid_slicer` — watertight exterior shell for slicer-generated infill,
  - `bionic_infill` — printable bionic lattice directly inside the STL (with drain holes when enclosed),
  - `hollow_shell` — hollow wall of specified perimeters with drain ports,
  - `formwork_fill` — printable stay-in-place/peel-away formwork or 2-part mold with pour funnel and air vents.

---

## 3. BioTop Internal Structure Catalog (Engine Evolution Map)

Instead of defaulting to a solid block, BioTop classifies and develops nine fundamental interior architectures:

| Key | Name | Physical & Biological Principle |
| :--- | :--- | :--- |
| `trabecular_bone` | **Trabecular / Bone Core** | Dense cortical outer shell thickening under bending/anchors + anisotropic Wolff trabeculae aligned along principal stress trajectories. |
| `tpms_minimal` | **TPMS Minimal Surfaces** | Gyroid, Schwarz-P, Schwarz-D, Neovius, I-WP, Lidinoid — zero mean curvature surfaces distributing multi-axial stress and heat smoothly. |
| `cellular_spinodoid` | **Spinodoid & Cellular / 3D Voronoi Foam** | Non-periodic, symmetry-defect-free microstructures (spinodoids, Plateau foams) with smooth anisotropy grading. |
| `avian_pneumatic` | **Avian / Pneumatic Septa Core** | Ultra-thin shell reinforced with internal transverse septa and struts like bird bones or bamboo culms to resist local buckling. |
| `hollow_shell` | **Hollow Shell / Tube** | Matter solely along the surface boundary (e.g., future wave/field sheet-forming); high second moment of area at minimal mass. |
| `micro_truss` | **Structural Micro-Trusses** | Octet-Truss, Kagome, Iso-Truss, and auxetic (negative Poisson's ratio) lattices — stretching-dominated efficiency. |
| `fgm_field` | **Functionally Graded Material (FGM / Organ Recipe)** | Continuous 3D density, Young's modulus, and fiber-orientation field with no sharp shell/core boundary for future multi-material fabricators. |
| `fractal_vascular` | **Fractal & Murray Vascular Hierarchy** | Multi-scale load-bearing branching combined with Murray's Law internal channels ($r_0^3 = r_1^3 + r_2^3$) for cooling, fluids, or routing. |
| `monolithic_solid` | **Free Solid Monolith** | Deliberate full-material cross-section (concrete, reinforced concrete, metal, stone) — in conceptual mode free from formwork or molding constraints. |

---

## 4. Rule for Users and AI Assistants (MorfoPilot, MCP, OpenClaw)

- **In `conceptual` mode:** never reject a form or internal structure because *"it cannot be 3D printed without supports"*, *"it cannot be unmolded"*, *"formwork would be impossible"*, or *"the nozzle is too thick"*. Judge purely by physics, stiffness-to-weight ratio, continuous force paths, and suitability of the chosen interior (bone core, hollow shell, or deliberate solid monolith).
- **In `print_3d` mode:** enforce hard real-world fabrication rules (bed fit, nozzle wall thickness, overhangs, drain holes, real formwork).

> 🌐 Origin essays: ["Ewolucja druku 3D: Stwarzarka" (2020)](https://quantumidea.pl/2020/02/04/ewolucja-druku-3d-stwarzarka-kolejny-poziomu-abstrakcji-procesu-produkcji/) · ["Dlaczego zacząłem?" (2020)](https://quantumidea.pl/2020/08/23/dlaczego-zaczalem/) · ["Creating Instead of 3D Printing"](https://quantumidea.tech/2026/10/27/creating-instead-of-3d-printing/)
