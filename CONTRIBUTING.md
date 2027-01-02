# Contributing to BIOTOP / BioTop Studio (PL / EN)

Dziękujemy za zainteresowanie współtworzeniem **BIOTOP / BioTop Studio** (*Stwarzarka / Stwarzanie Organiczne*)!  
Thank you for your interest in contributing to **BIOTOP / BioTop Studio** (*Creating Instead of 3D Printing*)!

---

## 🇵🇱 Wersja polska (PL)

### 1. Filozofia projektu — ochrona trybu koncepcyjnego Zero-Bias

**BIOTOP** powstał wokół zasady **oddzielenia czystej fizyki i morfogenezy od ograniczeń stołu drukarki**:
- **`bionic.design_scope = "conceptual"` (Tryb Koncepcyjny / Zero-Bias):** musi zawsze gwarantować pełną swobodę optymalizacji topologicznej **Hex8 MES**, morfogenezy **SKO**, ewolucji **GA/MAP-Elites**, kanałów **Murraya** oraz linii **Wolffa** — **bez** blokowania ani zniekształcania geometrii przez `printer_bed_mm`, `nozzle_mm` czy limity zwisów.
- **`bionic.design_scope = "print_3d"` (Tryb Druku 3D / Szalunku):** jest wyłącznym miejscem twardego audytu DfAM, podziału na części (`splitter.py`), kompensacji **Reality Bridge** i generowania form **Formwork**.
- **Ważna zasada dla PR:** żadna zmiana nie może przeciekać rygorów `print_3d` do ścieżki `conceptual`.

### 2. Konfiguracja środowiska lokalnego (`.venv`)

```bash
git clone https://github.com/inzbomba/BioTop-Revolution.git
cd BioTop-Revolution

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt -r requirements-speed.txt pytest

# Opcjonalnie uruchomienie serwera Web UI
python3 start.py
```

> **Uwaga:** dla stabilności wielowątkowych bibliotek BLAS w solverze Hex8 MES zalecamy ustawienie `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1` (zobacz `.env.example`).

### 3. Testy i weryfikacja przed wysłaniem PR

```bash
# Pełny zestaw testów Python (pytest)
PYTHONPATH=. .venv/bin/pytest tests/ -v

# Szybka weryfikacja głównych modułów i przełomów Stwarzarki
PYTHONPATH=. .venv/bin/pytest tests/ -v

# Walidacja składni JS (wymaga Node.js)
node --check biotopo/web/static/js/studio_app.js
node --check biotopo/web/static/js/morpho_lab.js
node --check biotopo/web/static/js/manufacturing.js
```

### 4. Wytyczne dla Pull Requestów (PR)

1. Twórz zmiany o wąskim, czytelnym zakresie i dołącz testy jednostkowe lub integracyjne w `tests/`.
2. **Nigdy nie commituj** plików z `workspace/` (poza `workspace/.gitkeep`), plików `.env`, kluczy API, nagrań `.webm`, archiwów `.tar.gz` ani zahardkodowanych ścieżek lokalnych (np. `/home/<user>`).
3. Zachowuj spójność dwujęzyczną UI (`data-i18n` / `I18N_KEY_MAP` PL + EN) przy dodawaniu nowych kontrolek w `biotopo/web/static/`.
4. W opisie PR wskaż, czy zmiana dotyczy `conceptual`, `print_3d`, solvera, UI, API/MCP czy dokumentacji.

### 5. Podwójna licencja (Dual-License)

Projekt jest udostępniany na warunkach **Dual-License** opisanych w pliku [`LICENSE`](LICENSE):
- **Użytek niekomercyjny:** bezpłatny w ramach **PolyForm Noncommercial License 1.0.0** (badania naukowe, edukacja, projekty prywatne i hobbystyczne).
- **Użytek komercyjny:** wymaga odrębnej pisemnej licencji komercyjnej od autora ([QuantumIdea.pl](https://quantumidea.pl) / [QuantumIdea.tech](https://quantumidea.tech)).

Przesyłając Pull Request, potwierdzasz, że masz prawo przekazać swój wkład i zgadzasz się na jego udostępnianie w ramach modelu Dual-License projektu.

---

## 🇬🇧 English Version (EN)

### 1. Core Philosophy — Protecting Zero-Bias Conceptual Mode

**BIOTOP** separates pure physical morphogenesis from additive manufacturing constraints:
- **`bionic.design_scope = "conceptual"` (Zero-Bias Conceptual Mode):** must always allow unrestricted **Hex8 FEM** topology optimization, **SKO** morphogenesis, **GA/MAP-Elites** evolution, **Murray** vascular channels, and **Wolff** stress trajectories — **without** clamping or altering results using `printer_bed_mm`, `nozzle_mm`, or overhang limits.
- **`bionic.design_scope = "print_3d"` (3D Print / Formwork Mode):** enforces strict DfAM checks, bionic splitting (`splitter.py`), **Reality Bridge** calibration compensation, and **Formwork** mold generation.
- **Hard PR rule:** changes to `print_3d` checks must never leak constraints into `conceptual` mode.

### 2. Local Development Setup (`.venv`)

```bash
git clone https://github.com/inzbomba/BioTop-Revolution.git
cd BioTop-Revolution

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt -r requirements-speed.txt pytest

# Launch local Web UI
python3 start.py
```

> **Tip:** keep `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1` set (see `.env.example`) for deterministic Hex8 FEM performance.

### 3. Tests & Checks Before Opening a PR

```bash
# Full Python test suite
PYTHONPATH=. .venv/bin/pytest tests/ -v

# Core breakthroughs & studio audit suites
PYTHONPATH=. .venv/bin/pytest tests/ -v

# JavaScript syntax checks (Node.js)
node --check biotopo/web/static/js/studio_app.js
node --check biotopo/web/static/js/morpho_lab.js
node --check biotopo/web/static/js/manufacturing.js
```

### 4. Pull Request Guidelines

1. Keep PRs focused and include automated tests under `tests/`.
2. **Never commit** runtime artifacts in `workspace/` (other than `workspace/.gitkeep`), `.env` secrets, `.webm` captures, `.tar.gz` backups, or hardcoded local user paths.
3. Maintain PL + EN parity (`I18N_KEY_MAP` / `data-i18n`) for any Web UI additions.
4. Clearly note whether your PR affects `conceptual` physics, `print_3d` DfAM, Web UI, API/MCP, or documentation.

### 5. Dual-License Notice

**BIOTOP / BioTop Studio** is dual-licensed (see [`LICENSE`](LICENSE)):
- **Noncommercial use:** free under **PolyForm Noncommercial License 1.0.0** (academic, scientific, educational, personal, and hobbyist work).
- **Commercial use:** requires prior written permission and a separate commercial license from the author ([QuantumIdea.tech](https://quantumidea.tech) / [QuantumIdea.pl](https://quantumidea.pl)).

By submitting a contribution, you confirm that you have the right to contribute the code and agree to its distribution under the project's Dual-License model.
