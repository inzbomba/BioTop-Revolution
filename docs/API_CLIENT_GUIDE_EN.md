# API Client & External Interfaces Guide — BIOTOP

**BIOTOP (BioTop Studio)** exposes a complete suite of programmatic interfaces allowing external tools (Python scripts, Node.js/TypeScript apps, CI/CD pipelines, Bash scripts, CAD environments such as FreeCAD and Blender, and MCP agents) to control the first-principles **Zero-Bias** design engine (using nature as a pattern to break free from traditional CAD habits), 3D FEM solver, SKO morphogenesis, casting **Formwork** shell/mold generator, and 3D print preparation pipeline.

---

## Table of Contents

1. [Overview of Available Interfaces](#1-overview-of-available-interfaces)
2. [Server Startup, Authentication, and CORS](#2-server-startup-authentication-and-cors)
3. [Interactive OpenAPI Documentation (`/docs`, `/redoc`)](#3-interactive-openapi-documentation-docs-redoc)
4. [Complete HTTP REST API Reference](#4-complete-http-rest-api-reference)
5. [Single-Request Automation Pipeline: `POST /api/pipeline/run`](#5-single-request-automation-pipeline-post-apipipelinerun)
6. [`BionicSpec` Schema and Partial Updates (`patch_spec`)](#6-bionicspec-schema-and-partial-updates-patch_spec)
7. [Official Python SDK (`biotopo.client.BiotopoClient`)](#7-official-python-sdk-biotopoclientbiotopoclient)
8. [Remote CLI Client (`./biotop_cli.sh` / `python -m biotopo.cli`)](#8-remote-cli-client-biotop_clish--python--m-biotopocli)
9. [MCP Server (`biotopo-studio`) for AI Agents](#9-mcp-server-biotopo-studio-for-ai-agents)
10. [Integration Examples (curl, Node.js, FreeCAD, Blender)](#10-integration-examples-curl-nodejs-freecad-blender)

---

## 1. Overview of Available Interfaces

| Interface | Entry Point | When to Use |
| :--- | :--- | :--- |
| **HTTP REST + OpenAPI** | `http://127.0.0.1:8080/api/*` | Integration from any language (C#, Rust, Go, Node.js, curl, n8n, web apps). |
| **AI Exchange (`biotopo.ai_exchange.v1`)** | `/llms.txt`, `/api/ai/exchange/*` | Bidirectional exchange with AI assistants (**OpenClaw**, bots, agents, web chats). See [AI Assistants Guide (EN)](AI_ASSISTANTS_GUIDE_EN.md). |
| **Python Client SDK** | `from biotopo import BiotopoClient` ([`biotopo/client.py`](../biotopo/client.py)) | Python apps, parametric scripts, tests, plugins. Depends only on the standard library + `httpx`. |
| **Remote CLI** | `./biotop_cli.sh` or `.venv/bin/python -m biotopo.cli` | Bash/Makefile/CI scripts, `exchange` commands for OpenClaw, and quick terminal control (supports `--json`). |
| **MCP Server (`stdio`)** | `.venv/bin/python -m biotopo.mcp_server` | Direct control by AI agents (Antigravity IDE, OpenClaw, Claude Desktop) with PNG preview returns. |
| **Serverless Local Mode** | `.venv/bin/python main.py --preset ...` / `--prompt ...` | One-shot generation from the command line without starting HTTP. |

---

## 2. Server Startup, Authentication, and CORS

### Starting the Server for External Clients

By default, the server listens locally on `http://127.0.0.1:8080`. To expose the API on a LAN interface or custom port:

```bash
./run_studio.sh --host 0.0.0.0 --port 8080
```

> **Concurrency Note:** All compute stages (Stages 1–4) are serialized server-side by `PIPELINE_LOCK`, and every state change increments `state_version`. External clients can call the API safely without data races. The server holds one active shared project (`STATE`), while multiple projects can be saved and loaded in `workspace/outputs/projects/`.

### Optional API Key Authentication (`BIOTOPO_API_KEY`)

By default on `127.0.0.1`, no API key is required. To enable authentication (recommended when binding beyond `localhost`):

```bash
export BIOTOPO_API_KEY="my-secret-api-key"
./run_studio.sh --host 0.0.0.0 --port 8080
```

When `BIOTOPO_API_KEY` is set:
- **`GET /api/health`**, **`GET /help`**, **`GET /llms.txt`**, and **`/static/*`** assets remain open (`/api/health` returns `"auth_enabled": true`).
- All other `/api/*` endpoints, as well as `/outputs/*`, `/ai_references/*`, `/docs`, `/redoc`, and `/openapi.json`, require the key via one of two headers:
  1. Header **`X-API-Key: my-secret-api-key`** (recommended),
  2. Header **`Authorization: Bearer my-secret-api-key`**.
- A key in the address (`?api_key=...`) is not accepted since 1.8.1: it would stay in the history of the browser and in logs. To download a file: `curl -H "X-API-Key: my-secret-api-key" -O http://127.0.0.1:8080/outputs/latest_bionic.stl`.
- Missing or invalid keys return **`401 Unauthorized`**.

### Client Tracking Headers (`X-Biotopo-Client`, `X-Biotopo-Tool`)
External agents and plugins may optionally send **`X-Biotopo-Client`** (e.g. `openclaw`, `antigravity_mcp`) and **`X-Biotopo-Tool`** (invoked tool name) so live activity log entries (`/api/activity` and Web UI) accurately attribute the source.

### CORS Configuration (`BIOTOPO_CORS_ORIGINS`)

By default, the server accepts browser requests only from its own address (same-origin): the Studio UI works as usual, while a foreign web page open in the browser cannot read the API or perform writes (POST/PUT/DELETE with a foreign `Origin` header returns `403`). Scripts, the CLI, the SDK and MCP send no `Origin`, so they are unaffected. If your own frontend runs on another address, add it:

```bash
export BIOTOPO_CORS_ORIGINS="http://localhost:3000,https://my-cad.company.local"
```

The old behaviour (any origin) is `BIOTOPO_CORS_ORIGINS="*"`, but only together with `BIOTOPO_API_KEY`.

### Address of the server (`BIOTOPO_ALLOWED_HOSTS`)

A foreign page can point its own name at `127.0.0.1` and pretend to be the page of the program. That is why, without settings, the program answers only under an IP address (also from a phone in the home network, e.g. `http://192.168.1.20:8080`), `localhost`, a name without a dot and a home name (`computer.local`, `.lan`, `.home.arpa`, `.internal`). A domain of your own has to be added:

```bash
export BIOTOPO_ALLOWED_HOSTS="cad.example.com,*.my-net.ts.net"
```

Otherwise the answer is `403` with an explanation and the setting to write. There is no such check when `BIOTOPO_API_KEY` is set or in the public demo (`BIOTOP_PUBLIC_DEMO=1`); domains from `BIOTOPO_CORS_ORIGINS` are allowed too.

---

## 3. Interactive OpenAPI Documentation (`/docs`, `/redoc`)

FastAPI automatically generates a full **OpenAPI 3.x** specification from Pydantic models (`BionicSpec`, `PipelineRunRequest`, etc.):

- **Swagger UI (interactive browser testing):** `http://127.0.0.1:8080/docs`
- **ReDoc:** `http://127.0.0.1:8080/redoc`
- **Raw OpenAPI JSON schema:** `http://127.0.0.1:8080/openapi.json`
- **Offline Documentation Center (PL / EN):** `http://127.0.0.1:8080/help`

---

## 4. Complete HTTP REST API Reference

### A. Diagnostics, Schemas, and Catalogs

| Method & Path | Description |
| :--- | :--- |
| `GET /api/health` | Lightweight health probe (`status`, `version`, `state_version`, `active_stage`, `auth_enabled`, FreeCAD/Blender availability). Exempt from `X-API-Key`. |
| `GET /api/version` | State version (`state_version`), active stage (`1..4`), `project_name`, `activity_version`, `active_operation`, `pending_antigravity_task`, and `active_ai_job`. |
| `GET /api/activity` | Backend/MCP activity log (`activity_log`, `activity_version`, `active_operation`), running AI job, and active task inbox entry. |
| `GET /api/schema` | Full `JSON Schema` for `BionicSpec`, coordinate system rule, and lists of all valid enums (`bio_patterns`, `construction_modes` — all 12 modes, `spatial_freedom_range`, `bionic_flair_range`, `nozzle_mm_options`, `split_styles`, `optimizer_methods`, `primary_load_modes`, `formwork_modes`, `zone_roles`, `zone_shapes`, `stroke_kinds`, `mesh_qualities`, `hardware_profiles`, `download_formats`). |
| `GET /api/catalog` | Dictionaries of materials (`materials`), pourable fill materials (`fill_materials` — 10 entries), reinforcements (`reinforcements` — 9 entries), presets (`presets` — 11 items including formwork & molds), printer profiles (`printer_presets`), gravity presets, and AI provider availability. |
| `GET /api/state` | Full Studio state including all metrics, print report, formwork report (`solver_meta.formwork_report`), file URLs, activity log, and catalogs (`materials`, `fill_materials`, `reinforcements`). |

### B. `BionicSpec` Specification and Presets

| Method & Path | Parameters / Body | Description |
| :--- | :--- | :--- |
| `GET /api/spec` | — | Returns only the current `BionicSpec` object as clean JSON. |
| `POST /api/spec` | Body: `BionicSpec`; Query: `stop_at_stage=4`, `provider_label="External API"` | Replaces the active project and runs the pipeline up to stage `1..4`. |
| `POST /api/update_spec` | Body: `BionicSpec` | Smart parametric update — automatically reuses cached Stage 2 (FEM) and Stage 3 (Mesh) when hashes match. |
| `POST /api/ai/validate_spec` | Body (optional): `BionicSpec` or `{"spec": ...}` | Deterministic validation of geometry, zones, connectivity, and printability before running FEM. |
| `POST /api/ai/patch_spec` | Body: `{"patch": {...}, "stop_at_stage": 1, "provider_label": "..."}` | Surgical update on the active model (deep-merge + `upsert_zones`, `remove_zones`, `upsert_strokes`, `remove_strokes`). |
| `POST /api/preset/{preset_id}` | Query: `stop_at_stage=4` | Loads a built-in preset and stops at stage `1..4`. |
| `POST /api/import_subscription_json` | Body: `{"json_text": "...", "stop_at_stage": 4, "provider_label": "...", "as_refinement": false, "strict": false}` | Parses JSON (including JSON fenced inside Markdown) and loads it into Studio. **Note:** defaults to `strict=false` for `.biotop.json` backwards compatibility; pass `strict=true` in automated clients/bots to enforce strict preflight validation (`HTTP 422` on errors). |

### C. 4-Stage Pipeline Control and Automation

| Method & Path | Body | Description |
| :--- | :--- | :--- |
| `POST /api/pipeline/run` | `PipelineRunRequest` | **Primary entry point for external programs** (details in Section 5). |
| `POST /api/stage/layout` | `{"spec"?: ..., "target_size_mm"?: [X,Y,Z], "uniform_scale"?: float, "preserve_bolt_holes": true}` | Stage 1: update dimensions/sketch and optionally scale while preserving bolt hole diameters. |
| `POST /api/stage/fem` | `Optional[BionicSpec]` | Stage 2: 3D Hex8 FEM calculation and stress voxel preview (`latest_fem_preview.ply`). |
| `POST /api/stage/mesh` | `Optional[BionicSpec]` | Stage 3: HD SDF mesh generation + `manifold3d` B-Rep booleans (runs Stage 2 automatically if cache is stale). |
| `POST /api/stage/print_prep` | `{"spec"?: ..., "split_for_bed": false, "add_dowel_pins": true, "printer_profile"?: "creality_k1", "split_style": "bio_wave_2d", "seam_clearance_mm"?: float, "stress_guided": true, "custom_cut_axis"?: "x"\|"y"\|"z", "custom_cut_offset_mm"?: float, "custom_cut_points"?: [[x1,y1,z1],[x2,y2,z2],[x3,y3,z3]], "auto_lay_flat": true}` | Stage 4: DfAM analysis (multi-criteria orientation including `-Z` upside-down, `tipping_ratio`, `bed_contact_area_mm2`, `support_marks_location`, 3D EDT `wall_audit` for `nozzle_mm`, composite skin+cavity mass), bed fit check, and optional bionic or user-defined plane splitting (works even when the model fits on the bed; `auto_lay_flat` orients halves onto their cut face, with `Ø4.2 mm` dowel sockets). |
| `design_preferences.priorities` | list of: `daylight`, `water_snow_runoff`, `easy_cleaning`, `simple_smooth`, `low_material` | optional goals of the user in `POST /api/ai/generate` and `/api/ai/start_job`; in `POST /api/ai/auto_generate` and `/refine_model` the field `priorities`. None by default. The form is up to the AI; saved in the project as `design_priorities` |
| `design_preferences` (other fields) | e.g. `bio_pattern`, `construction_mode`, `bionic_flair`, `material` + `apply_material` | give **only what the user chose himself**: the AI gets it as settings to keep. A field left out = the AI chooses it from the description. The program remembers the choice in the project (`design_choices`) |
| `POST /api/sketch` | `{task, show}`: preview of the force paths (a helper); returns `id`, `picture_url`, `variants` with files and `check_setup`. Schema and example: `GET /api/sketch/schema` |
| `POST /api/sketch/{id}/use` | `{variant, how: grow \| body, changes, check}`: when the user wants it: the generator grows the sketch, or a working body is made and goes to the check |
| `POST /api/sketch/{id}/edit` | `{variant, edits: [...]}`: a targeted correction in seconds, the forces are solved again. `op`: `remove`, `thickness` (`times`), `straight` (by `limbs`: numbers from the picture), `move` (`limb`, `point`, `by` or `to`), `add` (`points`, a new limb that carries), `extra` (`points`, `diameter`, `name`: rail, rim, hook, no forces in the sketch). The result is a new sketch with one variant |
| `POST /api/sketch/beside` | a sketch for the same supports and loads beside an imported body, with the differences |
| `POST /api/split/proposals` | `{"printer_profile"?, "split_style"?: "grown_calyx"}` → 1–3 layouts of places to cut: `layouts[]: {key, name, why, parts, plates, chosen, picture_url, places[]}`. Divides nothing. Pass `places` as `cut_places` |
| `GET /api/split/progress?id=…&wait_s=20` | a split started by `POST /api/stage/print_prep` with `"background": true`: `state` (`running`, `done`, `error`, `cancelled`, `gone`), `pl`/`en` what it does now, `steps`, `elapsed_s`. Finished parts are in `GET /api/state` (`split_report`). The same request sent again gets the same number. `POST /api/split/cancel?id=…` stops it |
| `GET /api/check/progress` | what the check computes now, `partial` with stresses while buckling or vibration are still computed; `POST /api/pipeline/cancel` stops it and keeps them |
| `POST /api/split/check` | multipart: `files` (one STL/OBJ/GLB/3MF per part, or one file with all of them, lying where they belong in the model) + `request` JSON (`units`, `clearance_mm`, `bed_mm`, `names`, `assembly`, `seams`, `made_by`) | Checks a split made by your own code with the same check as BioTop's own: closed parts, overlaps, real gap, missing and added material, bed, assembly without collisions. Shows the parts in the window. |

### C2. Your own body, the view, and the concept card (v1.6)

| Method & Path | Body | Description |
| :--- | :--- | :--- |
| `POST /api/body/import` | multipart: `file` (STL, OBJ, GLB, 3MF) or `path`, `request` = JSON, `check` = JSON options of `/api/final_check` or `off`, `parts` (optional separate elements) | Checks a body built outside the program with the same finished-body check and verdict. |
| `GET /api/body/schema` | – | Schema of `request`, size limits, material list. |
| `POST /api/view` | `{"mode": "stress", "camera": "iso", "section": "y", "split": true, "scale_figure": "human", "force_lines": true, "exploded": true, "capture": true}` | Sets the view in the open window. `skipped` says what this body cannot show and why. |
| `GET /api/view/snapshot?id=N` | – | Picture of that view (`capture: true`), once an open window has sent it. |
| `POST /api/concept/start` | `{"title": {"pl": "...", "en": "..."}, "scope": "full" \| "simple", "author": "..."}` | Starts the design procedure with gates. |
| `POST /api/concept/{id}/step` | multipart: `step`, `data` = JSON, `files` = pictures, `skip` = reason | Passes one gate or says what is missing; `next.send` is the schema of the next proof. |
| `GET /api/concept/{id}/card` | `?format=html\|json` | Concept card: one HTML file (PL and EN) and the same data as JSON. |

```bash
curl -s http://127.0.0.1:8080/api/body/import -F file=@bench.stl -F 'request={
  "units": "m", "material": "gl24h", "expected_size": [1.6, 0.4, 0.45],
  "supports": [{"name": "left", "box": [[0, 0.05], [0, 0.4], [0, 0.01]]}, {"name": "right", "box": [[1.55, 1.6], [0, 0.4], [0, 0.01]], "fix": "yz"}],
  "surface_loads": [{"name": "people", "total_n": 3000}, {"name": "cushions", "kpa": 0.1, "permanent": true}]}' -F 'check={"h_mm": 8}'
```

- **Units are never guessed.** Places are in file units and file axes, forces in newtons, pressures in kPa. `expected_size` stops the check when the size differs by more than 2%.
- **The body is never changed silently.** It must be closed and must not overlap itself. Repairs (`union`, `fill_holes`, `fix_normals`) happen only when named in `repair`; `body.operations` lists everything that was done.
- **`surface_loads`** act on the top of the body, once per column. `permanent: true` (paving, equipment) acts in every load case and adds its mass to vibrations. The same field exists as `loads.surface_loads` in a `BionicSpec`; the optimiser does not see it.
- **Brittle materials** (`tension` in the report): concrete, gypsum and geopolymer get the largest principal tension, its place and the share of the body above the cracking stress. The verdict does not depend on it.
- **Server paths** (`path`) are read only from the program workspace and from the folders in `BIOTOPO_FILE_ROOTS`.
- **`check_status`** says separately whether the check worked: `completed`, `failed` or `not_requested`. `status: "ok"` only means that the body can be checked.
- **`load_cases`**: `full` everywhere, `half_x-` and `half_x+` half of the length, `half_y-` and `side_y+` one side, `{"pattern": "point", "x": 0, "y": 0, "P": 1500}` a force downward alone, without zones, plates and snow (own weight stays). A load that no case has whole and in its own direction gives the verdict `incomplete` and an entry in `loads_left_out`.
- **Tipping over and sliding are not seen by the check**, because the supports hold the body. A factor of 99 means “99 or more”.
- **The step `check`** takes the body checked last in the program. The field `checked` says which one and lists the keys `biotop:...` for the comparison; the card shows the program's own drawing of that body.
- Prestress, joints, bolts and contact are not analysed: compute them yourself and give them in the card as `source: "agent"`.

### D. AI, Async Jobs, Critic, Parameter Assistant, and Reference Media

| Method & Path | Body / Parameters | Description |
| :--- | :--- | :--- |
| `POST /api/ai/generate` *(alias `/api/generate_ai`)* | `{"prompt": "...", "provider": "heuristic_bionic", "model_name": null, "effort": "high", "stop_at_stage": 4, "refine": false, "reference_ids": [], "design_preferences": {...}}` | Single-step model generation or modification from prompt. |
| `POST /api/ai/refine_model` | `{"refine_prompt": "...", "provider": "heuristic_bionic", "model_name": null, "effort": "high", "base_version_id": null, "manual_overrides": {...}, "strict": false, "stop_at_stage": 4, "mesh_quality": null, "lang": "en"}` | Targeted model refinement preserving current spec/strategy context and recording `v(N+1)`. `manual_overrides` accepts both flat and nested paths (e.g. `bionic.scale_model_mode`, `optimizer.symmetry`); response returns `applied_manual_overrides`, `ignored_manual_overrides`, and `diff` containing `stroke_changes` and `zone_changes`. Passing `strict=true` fails with `HTTP 422` if any override key is unsupported. |
| `POST /api/ai/start_job` | `StartAIJobRequest` (`prompt`, `provider`, `model_name`, `effort`, `max_iterations`, `force_full_iterations`, `refine`, `stop_at_stage`, `reference_ids`, `critic_provider`, `critic_model`, `architect_provider`, `architect_model`, `design_preferences`) | Starts the asynchronous `Generate → Critique → Refine` loop in background and returns `job_id`. |
| `GET /api/ai/job/{job_id}` | — | Returns job status (`running`, `completed`, `failed`, `cancelled`, `awaiting_antigravity`), progress, and iteration history. |
| `POST /api/ai/job/{job_id}/cancel` | — | Requests cancellation of a running AI job. |
| `POST /api/ai/upload_reference` | Multipart `file` (max 80 MB) | Uploads a reference photo or video (frames are extracted from videos). |
| `GET /api/ai/references` | — | Lists recently uploaded references and their `frame_urls`. |
| `POST /api/ai/critique` | `{"prompt": "...", "critic_provider": "claude_cli", "critic_model": null, "effort": "high", "reference_ids": [], "design_preferences": {...}}` | Evaluates the current 4-view model render using the specified AI Critic. |
| `POST /api/subscription_packet` | `{"prompt": "...", "refine": false, "model_name": null, "effort": "high", "max_iterations": 3, "reference_ids": [], "design_preferences": {...}}` | Builds a formatted prompt bundle for manual external LLM chat exchange. |
| `POST /api/ai/dispatch_antigravity` | `AntigravityDispatchRequest` (`prompt`, `model_name`, `effort`, `max_iterations`, `force_full_iterations`, `refine`, `reference_ids`, `critic_provider`, `critic_model`, `design_preferences`, `target_assistant`) | Writes a task to `workspace/ai_inbox/active_task.json` and `.md`. |
| `GET /api/ai/pending_task` | Query: `claim=false`, `assistant=null` | Reads the current task from inbox; `claim=true` transitions `pending` → `in_progress`. |
| `POST /api/ai/complete_pending_task` | `{"status": "completed", "notes": "...", "critic_review": {...}, "assistant_name": null}` | Completes the active inbox task or submits a `critic_review`. |
| `GET /api/ai/assistant/providers` | — | Lists Conversational Parameter Assistant providers with availability and billing tiers (`subscription`, `local`, `paid_api`, `offline`). |
| `POST /api/ai/assistant/chat` | `{"messages": [...], "lang": "en", "provider": "claude_cli", "model": null, "effort": "low", "current_params": {...}}` | Executes a conversational parameter-tuning turn (an answer at once or `pending`, with automatic fallback to `heuristic_assistant`). |
| `GET /api/ai/assistant/poll/{request_id}` | Query: `lang="en"` | Polls the result of a turn that returned `pending`. |

### D2. Universal AI Assistant Exchange (`biotopo.ai_exchange.v1`)

| Method & Path | Parameters / Body | Description |
| :--- | :--- | :--- |
| `GET /llms.txt` | — | Concise plain-text discovery card for AI agents (always open without API key). |
| `GET /api/ai/exchange/manifest` | — | Machine-readable JSON manifest (`protocol`, endpoints, CLI, MCP, OpenClaw skill). |
| `GET /api/ai/exchange/bundle` | Query: `include_spec=true`, `render_preview=false`, `include_preview_base64=false`, `include_schema_summary=false`, `include_references=true` | Exports a full exchange bundle (state, FEM/DfAM metrics, validation, download links, optional `spec`, `schema_summary`, and `base64` PNG). |
| `POST /api/ai/exchange/import` | `{"spec"?: ..., "patch"?: ..., "raw_text"?: ..., "assistant_name": "openclaw", "stop_at_stage": 4, "validate_only": false, "render_preview": true, "include_preview_base64": false, "complete_pending_task": false, "task_status": "completed", "notes": "", "critic_review"?: ...}` | Imports full `BionicSpec`, surgical `patch`, or raw Markdown/JSON text; `validate_only=true` runs preflight without mutating state. |
| `POST /api/ai/exchange/task` | `AIExchangeTaskRequest` (`prompt`, `target_assistant="any"`, ...) | Enqueues a task for any AI assistant (e.g., `openclaw`, `antigravity`). |
| `GET /api/ai/exchange/task` | Query: `claim=false`, `assistant=null` | Fetches and optionally claims the active task from the shared inbox. |
| `POST /api/ai/exchange/task/complete` | `CompleteTaskRequest` | Completes the active task on behalf of an assistant (`assistant_name`). |

### E. Previews, Projects, CAD Export, Docs, and Server Management

| Method & Path | Description |
| :--- | :--- |
| `GET/POST /api/preview_render` | Renders either a 4-view sheet (`view="sheet"`) or a single high-res view (`view="iso"\|"top"\|"front"\|"side"\|"bottom"\|"custom"`, default `1920×1080`, `width`/`height` in `320..4096`). Accepts query params or JSON body (`view`, `width`, `height`, `azimuth_deg`, `elevation_deg`, `show_stress`, `transparent_bg`, `show_axes`, `show_title`, `include_zones`). Unknown keys in a POST JSON body are reported in `warnings`. |
| `GET/POST /api/plate_stress_map` | Generates/returns a top-down Von Mises plate stress map (`latest_plate_stress_top.png`, `latest_plate_stress_grid.json`, `png_base64`, `low_stress_area_pct`). Supports `cut_skylights` (`bool`), `stress_threshold_mpa` (`float \| null`), `max_area_pct` (`0..75`, default `25.0`), and `recalculate` (`bool`). |
| `POST /api/architectural/tree_support` | Synthesizes a 3D graphic-statics force-equilibrium arboreal support `BionicSpec` + statics audit (`TreeSupportRequest`: `project_name`, `roof_size_xy_mm`, `roof_thickness_mm`, `roof_z_mm`, `trunk_bases_xy`, `branch_targets_per_tree`, `branch_split_ratio_z`, `surface_pressure_kpa`, `material_id`, `model_scale`, `target_safety_factor`, `flat_top_roof`, `scale_model_mode`, `apply_to_state`, `stop_at_stage`). |
| `POST /api/architectural/shell_formfind` | Body (metres of the real object): `ellipse: [a, b]` or `outline`, `crown_z` or `n0`, `thickness`, `q_uniform`, `eyes` (openings with an arch), `soil`, `model_scale`; `apply_to_state: true` makes the form the current project (shell, rim, arches of the openings, supports, the whole load and its halves), `stop_at_stage` 1–4. Shell from force equilibrium: `summary`, `primitive`. `summary.flattest` is the factor against buckling at the flattest place from a formula (concrete in the long run by default, at least 3 is needed); `summary.notices` says when it is too small. |
| `POST /api/audit/geometry` | Looks for holes that are not in the design in plates, shells and walls: `ok`, a sentence in `pl` and `en`, details in `plate_continuity`. |
| `GET /api/projects` | Lists saved `.biotop.json` projects. |
| `POST /api/projects/save` | Saves the active (or body-supplied) project: `{"name": "My_Project", "spec"?: {...}}`. |
| `POST /api/projects/{project_id}/open` | Loads a saved project and runs the pipeline up to its saved stage. |
| `DELETE /api/projects/{project_id}` | Deletes a saved project from server storage. |
| `GET /api/project/export_bundle` | The `.biotop.zip` package: the project, STL files and the rest. A body from a file is inside (`bodies/`). The `.biotop.json` alone has only its fingerprint. |
| `POST /api/project/import_bundle` | multipart `file`: opens a `.biotop.zip` package, also on another computer. A bad package gives `422` and the present project does not change. |
| `POST /api/open_freecad?launch_gui=true` | Generates `.FCStd` and `_interfaces.step` (defaults to `launch_gui=true`; pass `?launch_gui=false` for headless automation). |
| `POST /api/open_blender?launch_gui=true` | Generates `.blend` scene (defaults to `launch_gui=true`; pass `?launch_gui=false` for headless automation). |
| `GET /api/download/{fmt}` | Downloads the generated binary/JSON artifact. Allowed `fmt` values: **`stl`**, **`obj`**, **`ply`**, **`step`**, **`blend`**, **`split_zip`**, **`formwork_zip`** (2-part or `open_top` mold archive), **`skeleton_json`** (also at `GET /api/download/skeleton_json` — exports `biotopo.skeleton.v1` sampled curves & clustered nodes). |
| `GET /api/docs/user-manual` / `GET /api/docs/api-guide` / `GET /api/docs/ai-assistants` | Returns built-in Markdown documentation; optional query parameter `?lang=pl\|en` selects Polish (default) or English. |
| `POST /api/server/shutdown` | Gracefully shuts down the BIOTOP server process (`SIGTERM`). |

### F. A/B/C Variant Gallery (Isolated Concept Comparison)

| Method & Path | Body | Description |
| :--- | :--- | :--- |
| `POST /api/variants/generate` | `{"spec"?: BionicSpec, "variants"?: [...], "mesh_quality": "draft", "resolution_preset": "local_fast"}` | Generates up to 3 isolated A/B/C structural variants (separate fast FEM + SDF + PNG + STL runs) without overwriting active `STATE`. Artifacts are stored under `workspace/outputs/variants/var_<id>/` with automatic disk rotation keeping the last 10 batches (`MAX_VARIANT_BATCHES_ON_DISK = 10`). |
| `GET /api/variants/latest` | — | Returns the latest generated variant batch (`batch_id`, `elapsed_s`, `variants` with metrics and `preview_url` / `stl_url`). |
| `POST /api/variants/select` | `{"batch_id": "var_...", "variant_id": "A", "run_hd": true, "target_quality": "high"}` | Loads the chosen variant into active `STATE` and optionally rebuilds it at target HD quality up to Stage 4 (`exact_cad_booleans=true`). |

---

## 5. Single-Request Automation Pipeline: `POST /api/pipeline/run`

If an external application wants to execute the entire workflow (loading/generating a model, patching, scaling, FEM, bed splitting, 4-view rendering, and CAD export) in **a single HTTP request**, use `POST /api/pipeline/run`.

### Request Fields (`PipelineRunRequest`)

| Field | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `spec` | `BionicSpec \| null` | `null` | Full starting specification (highest priority). |
| `preset_id` | `string \| null` | `null` | Built-in preset ID (e.g. `"femur_cantilever"`). |
| `prompt` | `string \| null` | `null` | Text design description when neither `spec` nor `preset_id` is given. If all three are omitted, runs on the active server project. |
| `provider` | `string` | `"heuristic_bionic"` | AI provider used for `prompt`. |
| `model_name` | `string \| null` | `null` | Explicit AI model identifier for `prompt`. |
| `effort` | `string` | `"high"` | AI reasoning effort (`"low" \| "medium" \| "high" \| "xhigh" \| "max"`). |
| `refine` | `bool` | `false` | If `true`, refines the current active model instead of building from scratch. |
| `reference_ids` | `string[]` | `[]` | List of uploaded photo/video reference IDs. |
| `design_preferences` | `object \| null` | `null` | Design preferences passed to the AI router. |
| `patch` | `object \| null` | `null` | Partial update applied onto the base `spec` (supports `upsert_zones`, `upsert_strokes`, `remove_zones`, `remove_strokes`). |
| `target_size_mm` | `[X, Y, Z] \| null` | `null` | Target bounding envelope in mm. |
| `uniform_scale` | `float \| null` | `null` | Uniform scale multiplier (alternative to `target_size_mm`). |
| `preserve_bolt_holes` | `bool` | `true` | Keeps bolt hole diameters constant while scaling. |
| `stop_at_stage` | `int (1..4)` | `4` | Target final stage (`1`=Layout, `2`=FEM, `3`=HD Mesh, `4`=DfAM/Split). |
| `printer_profile` | `string \| null` | `null` | Printer profile ID (e.g. `"creality_k1"`, `"bambu_x1c"`, `"prusa_xl"`). |
| `split_for_bed` | `bool` | `false` | Automatically split the model to fit the printer bed in Stage 4. |
| `add_dowel_pins` | `bool` | `true` | Add `Ø4.2 mm` dowel alignment sockets during splitting. What to put into them is in `split_report.dowels` (count, diameter, length, measured in the finished parts), in the steps and in the guide. |
| `split_style` | `string` | `"bio_wave_2d"` | Bionic seam geometry style: `"grown_bud" \| "grown_liana" \| "grown_calyx" \| "grown_smooth" \| "grown_suture"` (these four only with `split_mode`) \| `"bio_wave_2d" \| "organic_dovetail" \| "cranial_suture" \| "scarf_wave" \| "flat" \| "voussoir_wedge" \| "osteomorphic_tia" \| "tapered_dovetail" \| "branch_bayonet" \| "condyle_tendon" \| "locking_suture"`. |
| `split_mode` | `string?` | `null` | 1.6: `"auto"` cuts and joins every branch on its own and explains every seam; `"manual"` uses `split_style` everywhere; `"mix"` shares out `mix_styles`. `null` keeps the split of 1.5. A joint that does not fit gives HTTP 422 with `{pl, en, code, suggest}`. |
| (result) `assembly_plan[].motion` | `object?` | – | Way in along a screw, an arc or straight from the side: `{kind: "screw"\|"arc"\|"straight", direction, axis, axis_point_mm, lead_mm\|radius_mm, travel_mm, seat_mm, reach_mm}`; the part leaves along `axis`, turning by the right-hand rule. `twist` stays for the bayonet. |
| `mix_styles` | `string[]?` | `null` | Joints for `"mix"`, at least two. |
| `allow_substitute` | `bool` | `false` | `manual` / `mix`: a glued joint picked by the program where the chosen one does not fit, instead of a refusal. Such seams have `substituted: true`. It also works for a joint chosen in `cut_places`. |
| `swell_seams` | `bool` | `false` | Branches get a little thicker round the seams; the added volume is in `notices` (`swollen`). Only `POST /api/stage/print_prep`. |
| `cut_places` | `object[]?` | `null` | Cuts across single branches instead of cuts of the program: `[{point_mm: [x,y,z], normal?: [x,y,z], joint?: "auto"\|"grown_bud"\|"grown_liana"\|"grown_calyx"\|"grown_smooth"\|"grown_suture"\|"bio_wave_2d"\|"flat", clearance_mm?, look?: "visible"\|"hidden", slide_direction?: [x,y,z]}]`. A branch held at both ends needs two points. When a joint that clicks was chosen and the point will not do, the program takes the nearest good place on the same branch (`cut_diagnostics[].moved_mm`, `moved_to_mm`, notice `place_moved`). Only `POST /api/stage/print_prep`. |
| `allow_deviations` | `bool` | `false` | Without `split_mode`, self-locking styles: return the parts even when they exceed the bed, gain over 5% of material or cannot be assembled. |
| `seam_clearance_mm` | `float? (0.0..0.6)` | `null` | One gap for every seam [mm]. Without it: the calibration of the printer, and when there is none, `0.10` in `grown_*` joints and `0.20` in the others and in the one-style split. The report gives the gap of every seam (`seams[].clearance_mm`) and a summary (`seam_gaps`). `0.10` comes from one test print: PLA, seams of about 10 mm. |
| `seam_look` | `"visible" \| "hidden"` | `"visible"` | `hidden`: petals of `grown_bud`, `grown_liana` and `grown_calyx` stay inside, one calm line shows outside, the hook is weaker. Where it cannot be done the seam stays visible and `seams[].visible_because` says why. Only `POST /api/stage/print_prep`. |
| `bone_core` | `bool \| object?` | `null` | A middle like in a bone for the parts to print. `true` or `{strength: 0..1 (0 lighter, 1 stronger; 0.5), cortical_shell_mm?, trabecular_porosity? (0.1..0.8), trabecular_scale_mm?}`. Without `split_for_bed` the whole body stays one part. Print with 100% infill, lying as in the file. The STL files then lie as on the plate and `parts[].in_place_url` holds the solid shape in its place in the model. Mass, source of the stresses (`stress`), reasons (`parts[].why`) and drain holes: `split_report.bone_core`. |
| `stress_guided` | `bool` | `true` | Shift cut planes toward lower FEM stress regions (`latest_stress.ply`). |
| `render_preview` | `bool` | `false` | Render a 4-view PNG preview after completion. |
| `include_zones` | `bool` | `true` | Overlay boundary zones onto the 4-view preview. |
| `provider_label` | `string \| null` | `null` | Custom source label shown in UI activity history. |
| `export_freecad` | `bool` | `false` | Also export `.FCStd` and `.STEP`. |
| `export_blender` | `bool` | `false` | Also export `.blend`. |
| `include_full_state` | `bool` | `false` | If `true`, embeds the full `_state_response()` payload under `state`. |

**The Calyx that clicks (v1.8.1).** `split_style: "grown_calyx"` or `"grown_smooth"` (no step on the skin) with `split_mode: "manual"`: a wedge of 4°, pushed straight in. Push until the second click. After the first one it can still be taken apart, after the second one it holds for good. Any solid section from 9 mm (a round rod from 14 mm, smooth 4 mm more), several branches in one cut too. It clicks on branches, legs and thicker beams. Thin boards and plates usually end up glued; at every seam the program says why. Round ones of about 19–27 mm were printed, others are calculated. The answer is in `split_report.seams[]`: `glue` (`drop` = dry, a drop for a large force; `full` = glue the whole face), `dots` (dots of the pair), `grown: {clicks, clicks_not_because, clicks_if, shape, printed, push_n, how_to_push, glue_cm2, glue_times, deeper_mm, press_limit_n}`. Step by step: [`AI_ASSISTANTS_GUIDE_EN.md`](AI_ASSISTANTS_GUIDE_EN.md), “Split into parts and join them with a Calyx”.

### Response Structure
```json
{
  "status": "ok",
  "project_name": "My_Bracket",
  "state_version": 12,
  "active_stage": 4,
  "stage_status": {"layout": "ready", "fem": "ready", "mesh": "ready", "print_prep": "ready"},
  "stage_timings": {"layout": 0.01, "fem": 2.1, "mesh": 6.4, "print_prep": 0.4},
  "validation": {"ok": true, "is_valid": true, "errors": [], "warnings": [], "metrics": {...}, "formatted": "...", "notices": []},
  "notices": [{"code": "voxel_size_raised", "level": "warning", "pl": "...", "en": "..."}],
  "solver_meta": {"safety_factor": 2.41, "max_von_mises_mpa": 18.2, "faces": 42180, "...": "..."},
  "print_report": {
    "is_watertight": true,
    "volume_cm3": 24.5,
    "selected_mass_g": 28.2,
    "nozzle_mm": 0.4,
    "min_wall_target_mm": 1.2,
    "measured_min_wall_mm": 1.65,
    "thin_wall_pct": 0.0,
    "wall_thickness_ok": true,
    "wall_audit": {
      "nozzle_mm": 0.4,
      "min_wall_target_mm": 1.2,
      "measured_min_wall_mm": 1.65,
      "median_wall_mm": 2.4,
      "thin_wall_pct": 0.0,
      "wall_thickness_ok": true,
      "status_label": "OK (drukowalne)",
      "source": "voxel_edt_3d"
    },
    "...": "..."
  },
  "bed_fit": {
    "fits_on_bed": true,
    "fits_without_rotation": true,
    "recommended_rotation_z_deg": 0.0,
    "recommended_rotation_xyz_deg": [0.0, 0.0, 0.0],
    "...": "..."
  },
  "split_report": {
    "parts_count": 2,
    "split_style": "bio_wave_2d",
    "seam_clearance_mm": 0.2,
    "stress_guided_used": true,
    "cut_diagnostics": [
      {"axis": "X", "nominal_mm": 0.0, "chosen_mm": -6.5, "shift_mm": -6.5, "stress_guided_applied": true}
    ],
    "zip_url": "/outputs/latest_split_parts.zip",
    "parts": ["..."]
  },
  "preview": {"preview_path": "...", "preview_url": "/outputs/renders/preview_latest.png?v=...", "is_blueprint": false},
  "exports": {},
  "downloads": {
    "stl": "/api/download/stl",
    "obj": "/api/download/obj",
    "ply": "/api/download/ply",
    "step": "/api/download/step",
    "blend": "/api/download/blend",
    "split_zip": null
  },
  "spec": { "...": "..." }
}
```

**`notices`: read them before you trust the result.** Each entry `{code, level, pl, en}` says what the program did differently than the spec asked (`level: "warning"`) or what is good to know (`"info"`). They come from the validator, the finished body, the finished-body check and the precast split; `/api/state`, `/api/pipeline/run`, `/api/ai/validate_spec`, `/api/final_check` and the MCP tools return them. A notice never changes the verdict. Common codes: `unknown_fields`, `cutout_removed_nothing`, `keep_out_removed_nothing`, `voxel_size_raised`, `plate_thickness_differs`, `deflection_over_limit` (above L/250), `force_on_small_patch` (a large force of a person or of goods on a tiny patch; `fix` offers a real one), `half_load_not_checked` (only the full load was computed; `fix` adds the halves), `load_stays_for_months` (a weight that stays), `hole_not_in_design` (a hole in a plate, shell or wall that is not in the design), `wall_under_three_elements`, `part_over_transport_size`, `part_falls_apart`, `precast_settings_unused`, `fenestration_beso_not_built`, `strength_not_checked`. Where another run of the check settles the matter, the entry (and the verdict) also carries `call` with its options.

**Is the finished body checked?** A form made or corrected by an AI is checked right after it is built, whatever `optimizer.final_check` its JSON brings. Only the user switches this: `POST /api/final_check/config` `{"final_check": "off" | "auto"}`; the choice is saved with the project (`optimizer.final_check_by_user`). While a body is not checked, `solver_meta` has `strength_checked: false`, no `safety_factor` and `strength_target_met: null`; the rough estimate of the optimiser stands under `safety_factor_coarse`. Run `POST /api/final_check`. The environment variable `BIOTOPO_FINAL_CHECK=off` switches the automatic check off on a slow server.

---

## 6. `BionicSpec` Schema and Partial Updates (`patch_spec`)

### Coordinate System (Critical Rule!)
- Units are **model millimeters (`mm`)**.
- The origin **`(0, 0, 0)` is always at the center of `bounding_box_mm = [bx, by, bz]`**.
- All zone centers and stroke points must lie within `x ∈ [-bx/2, bx/2]`, `y ∈ [-by/2, by/2]`, `z ∈ [-bz/2, bz/2]`.

### Core `BionicSpec` Fields

1. **`zones` (`FunctionalZone[]`)** — functional boundary zones:
   - `role`: `"anchor"` (fixed support), `"ground_contact"` (ground contact foot), `"load"` (applied force zone `force_vector: [Fx, Fy, Fz]` in N), `"keep_out"` (void/clearance zone), `"solid_body"` (auxiliary solid), `"room_cavity"` (architectural interior), `"opening"` (door/window/skylight).
   - `shape`: `"cylinder"`, `"sphere"`, `"box"`, `"dome"`, `"ellipsoid"`.
   - Note for `box` / `dome` / `ellipsoid`: `radius` = half-size along `X`, `hole_radius` = half-size along `Y`, `height` = full height along `Z` (`rounded_mm` fillets `box` edges). For `cylinder`: `radius` = outer radius, `hole_radius` = bolt bore radius (`0` = solid cylinder), `axis` in `"x" | "y" | "z"`.
   - `add_solid_boss`: `Optional[bool]` (`null` = legacy auto; `false` = apply surface load on a `load` zone without creating a protruding solid boss block).
   - `preserve_exact_thickness`: `bool` (`false` by default; for `role == "solid_body"`, preserves exact specified thickness without organic inflation or smoothing).

2. **`strokes` (`OrganicStroke[]`)** — smooth 3D curves (especially for `organic_sculpt`):
   - `kind`: `"spine"` (branch/arm/leg), `"plate"` (shell/panel/seat with `flatten_z`), `"ring"` (ring/eyelet/wheel-arch — `points: [[cx, cy, cz]]` or `[[cx, cy, cz], [nx, ny, nz]]`), `"cutout"` (smooth subtraction).
   - `flat_top`: `bool` (`false` by default; for `kind == "plate"`, clamps the upper surface to a flat plane without capsule waviness or rib blend bulge).
   - `surface_pressure_kpa`: `float` (`0.0..5000.0`, default `0.0`; distributed surface pressure [kPa] applied directly onto `plate` strokes without creating solid load boss blocks).
   - `mode_hint`: optional (`null` by default) per-stroke local structural form override — any of the 10 base construction modes (`"solid_shell" | "openwork_lattice" | "skeletal_truss" | "exoskeleton_ribs" | "double_skin" | "hyper_spatial" | "graded_cellular" | "geodesic_diagrid" | "ribbed_monocoque" | "tension_membrane"`), e.g., `"solid_shell"` for a seat, `"geodesic_diagrid"` for a backrest, `"skeletal_truss"` for legs.

3. **`bionic` (`BionicParameters`)**:
   - `archetype`: `"mechanical_bracket" | "bionic_architecture" | "botanical_column" | "organic_sculpt"`
   - `construction_mode`: `"solid_shell" | "openwork_lattice" | "skeletal_truss" | "exoskeleton_ribs" | "double_skin" | "hyper_spatial" | "graded_cellular" | "geodesic_diagrid" | "ribbed_monocoque" | "tension_membrane" | "auto_supreme" | "hybrid_mix"`
   - `construction_modes_mix`: list of base structural modes to blend spatially by FEM stress & geometry (for `hybrid_mix` / `auto_supreme`)
   - `bio_pattern`: `"solid" | "plant_venation" | "arboreal_canopy" | "trabecular_bone" | "voronoi_truss" | "gyroid" | "schwarz_p" | "bamboo_nodes" | "honeycomb_diatom" | "nautilus_spiral" | "euplectella_glass" | "bouligand_helicoid" | "auto_supreme" | "hybrid_mix"`
   - `bio_patterns_mix`: list of patterns when `bio_pattern == "hybrid_mix"`
   - `spatial_freedom`: `0.0..1.0`
   - `bionic_flair`: `0.0..1.0` (default `0.55`; bionic sculptural expressiveness & AI architectural imagination: `0.0` = restrained CAD, `1.0` = avant-garde organic sculpture)
   - `material_purpose`: `0.0..1.0` or `null` (default; `0.0` = spare the material, `0.5`/`null` = as always, `1.0` = generous for comfort and looks). Sent alone in a patch (`{"bionic": {"material_purpose": 1}}`) it rebuilds the thicknesses of the open project; `purpose_base` at the top level is kept by the program, do not write it
   - `volume_fraction`: `0.05..0.90` (`force_form`: `0.01..0.90`)
   - `cortical_shell_mm`: `0.4..200.0`, `organic_blend_radius`: `1.5..250.0`, `smoothing_iterations`: `0..30`, `simp_iterations`: `5..80`
   - `trabecular_scale_mm`: `2.0..500.0`
   - `trabecular_porosity`: `0.0..0.85`
   - `mesh_quality`: `"draft" | "standard" | "high" | "ultra"`
   - `hardware_profile`: `"local_fast" | "local_rtx3060" | "high_end_workstation"`
   - `exact_cad_booleans`: `bool`, `flat_base_cut`: `bool`, `hollow_wall_mm`: `0.0..200.0`
   - `clip_to_bounding_box`: `bool` (default `false`; hard-clips final SDF geometry to `spec.bounding_box_mm`)
   - `scale_model_mode`: `bool` (default `false`; nozzle-aware auto-thickening for architectural/engineering scale models with a 1:1 full-scale thickness delta report)
   - `fenestration_max_area_pct`: `float` (`0.0..75.0`, default `25.0`; maximum area fraction [%] removed by plate skylight/fenestration cutouts)
   - `fenestration_stress_threshold_mpa`: `Optional[float]` (`>= 0.0`, default `null`; Von Mises stress threshold [MPa] below which plate skylights are cut)
   - `nozzle_mm`: `0.15..2.0` (default `0.4`; FDM extruder nozzle diameter [mm] for hard DfAM minimum wall-thickness 3D EDT audit)
   - `min_wall_mm`: `Optional[float]` (`0.4..20.0`, default `null`; explicit minimum printable wall thickness [mm] — if `null`, derived from `nozzle_mm` & `print_material`)
   - `printer_profile` / `printer_bed_mm`: `[X, Y, Z]`
   - `formwork` (`FormworkSettings`): optional casting-shell & split-mold parameters (`enabled`: `bool`, `mode`: `"stay_in_place" | "peel_away" | "removable_mold" | "open_top"`, `fill_material`: e.g. `"epoxy_resin" | "pu_foam_structural" | "uhpc_concrete"`, `reinforcement`: e.g. `"chopped_carbon_fiber" | "basalt_fiber" | "carbon_rods" | "steel_rebar"`, `reinforcement_pct`: `0..55`, `wall_mm`, `auto_wall_thickness`, `dimension_reference`: `"outer" | "inner"`, `pour_axis`: `"+z" | "-z" | "+x" | "-x" | "+y" | "-y"`, `pour_port_mm`, `add_pour_funnel`, `vent_hole_mm`, `num_vents`, `auto_adjust_ports_for_flow`: `bool` default `true`, `internal_ties`, `inner_grip`, `rebar_channels`, `rebar_diameter_mm`, `mold_style`: `"contoured" | "block"`, `mold_wall_mm`, `parting_clearance_mm`, `use_composite_in_fem`).

4. **`material` and `print_material`**: `"pla"`, `"petg"`, `"asa"`, `"pa_cf"`, `"tpu"`, `"resin_tough"`, `"pa12_sls"`, `"alsi10mg"`, `"ti64"`, `"ss316l"`, `"concrete_3dp"`, `"concrete"` (`min_feature_mm = 15.0`), `"reinforced_concrete"`, `"gypsum"` (structural/alpha casting gypsum, `E = 8500 MPa`, `min_feature_mm = 6.0`), `"geopolymer"`, `"wood_composite"`.

5. **`loads` (`LoadSettings`)**: `gravity_g`, `gravity_dir`, `dynamic_factor`, `snow_kpa`, `wind_kpa`, `wind_dir_deg`, `load_combination` (`"simultaneous" | "separate"`), `primary_load_mode` (`"auto" | "custom"`), `primary_load_dir`, `model_scale`, `include_self_weight`, `self_weight_factor`, `live_load_mass_kg`, `gravity_scales_live_load`.

6. **`optimizer` (`OptimizerSettings`)**: `method` (`"simp" | "stress_constrained" | "bone_remodeling" | "sko_tree" | "auto_supreme" | "hybrid_mix" | "force_form"`), `methods_mix`, `max_iterations` (`10..200`), `penal` (`1.0..5.0`), `filter_radius_mm`, `rib_side` (`"outside" | "inside"`), `target_safety_factor` (`1.0..10.0`), `stress_limit_mpa`, `symmetry` (`List["x"|"y"|"z"]`, default `[]` — enforces mirror symmetry on density/sensitivity fields during FEM optimization), `final_check` (`"off" | "auto"`), `sf_source` (`"coarse" | "final_body"`).

### Surgical Updates via `patch_spec` (or `patch` in `/api/pipeline/run`)

Instead of resending the entire `zones`/`strokes` list, you can use `upsert_zones`, `remove_zones`, `upsert_strokes`, and `remove_strokes` (matched by `name`):

```json
{
  "bionic": {"bio_pattern": "voronoi_truss", "mesh_quality": "standard"},
  "upsert_zones": [
    {"name": "load_lug_M6", "force_vector": [0.0, 0.0, -450.0]}
  ],
  "remove_strokes": ["old_rib"]
}
```

> You can always inspect the live schema from a running server via `GET /api/schema` or `GET /api/catalog`.

---

## 7. Official Python SDK (`biotopo.client.BiotopoClient`)

[`biotopo/client.py`](../biotopo/client.py) does not import heavy numerical libraries (`numpy`, `scipy`, `trimesh`) — it only requires Python 3 and `httpx`. You can import it directly or copy it as a standalone module into external apps.

### SDK Exceptions
- `BiotopoError` (base class)
- `BiotopoConnectionError` (server unreachable)
- `BiotopoTimeoutError` (request/job timeout)
- `BiotopoAPIError` (HTTP 4xx/5xx error — exposes `.status_code`, `.detail`, `.response_text`)

### Quick Example
```python
from biotopo import BiotopoClient, BiotopoAPIError

with BiotopoClient("http://127.0.0.1:8080", api_key=None) as client:
    print("Health:", client.health())

    # 1. Load preset, scale to 160x50x80 mm, and run full pipeline
    res = client.run_pipeline(
        preset_id="femur_cantilever",
        target_size_mm=(160.0, 50.0, 80.0),
        patch={"bionic": {"mesh_quality": "standard"}},
        stop_at_stage=4,
        render_preview=True,
    )
    print("SF:", res["solver_meta"]["safety_factor"])

    # 2. Download output files
    client.download_file("stl", "bracket.stl")
    client.render_preview(save_to="views_4x.png")
```

### Main `BiotopoClient` Methods
- **Diagnostics & Catalogs:** `health()`, `wait_until_ready()`, `get_version()`, `get_activity()`, `get_state()`, `get_spec()`, `get_schema()`, `get_catalog()`.
- **Specification:** `load_preset()`, `validate_spec()`, `apply_spec()`, `update_spec()`, `patch_spec()`.
- **Pipeline:** `run_layout()`, `run_fem()`, `run_mesh()`, `run_print_prep()`, `run_stage()`, `run_pipeline()`.
- **AI & Media:** `generate_ai()`, `start_ai_job()`, `get_ai_job()`, `wait_for_ai_job()`, `cancel_ai_job()`, `upload_reference()`, `list_references()`, `critique_current_model()`, `dispatch_antigravity()`, `get_pending_task(claim=..., assistant=...)`, `complete_pending_task()`.
- **AI Exchange (`biotopo.ai_exchange.v1`):** `get_exchange_manifest()`, `export_exchange_bundle()`, `import_exchange_bundle()`, `dispatch_exchange_task()`, `get_exchange_task()`, `complete_exchange_task()`.
- **Preview, Projects, Export:** `render_preview(save_to=...)`, `list_projects()`, `save_project()`, `open_project()`, `delete_project()`, `export_freecad()`, `export_blender()`, `download_bytes(fmt)`, `download_file(fmt, dest_path)`, `shutdown_server()`.

Ready-to-run starter scripts are available in [`examples/api_quickstart.py`](../examples/api_quickstart.py) and [`examples/api_custom_bracket.py`](../examples/api_custom_bracket.py).

---

## 8. Remote CLI Client (`./biotop_cli.sh` / `python -m biotopo.cli`)

The remote CLI lets you drive a running BIOTOP server from the terminal, shell scripts, and CI/CD pipelines. Adding `--json` prints clean, parseable JSON to `stdout`.

```bash
# Check status and list presets
./biotop_cli.sh health
./biotop_cli.sh presets --json

# Validate a custom BionicSpec JSON file
./biotop_cli.sh validate my_spec.json

# One-shot run: preset + resize + render + download
./biotop_cli.sh run --preset femur_cantilever --size 160 50 80 --stage 4 --preview
./biotop_cli.sh download stl ./output.stl

# Stage 4 with printer bed splitting and ZIP download
./biotop_cli.sh stage 4 --printer bambu_x1c --split
./biotop_cli.sh download split_zip ./parts.zip

# Async AI job with wait
./biotop_cli.sh job start "PETG bracket for 300 N" --provider heuristic_bionic --wait

# AI Assistant Exchange (OpenClaw / external agents)
./biotop_cli.sh exchange manifest --json
./biotop_cli.sh exchange export --preview --with-schema --out ./bundle.biotop-exchange.json
./biotop_cli.sh exchange import ./ai_response.json --assistant openclaw --stage 4
./biotop_cli.sh exchange task-get --claim --assistant openclaw --json
./biotop_cli.sh exchange task-complete --assistant openclaw --notes "Optimized"
./biotop_cli.sh activity

# Environment variables:
BIOTOPO_STUDIO_URL="http://127.0.0.1:8080" BIOTOPO_API_KEY="secret" ./biotop_cli.sh spec --json
```

---

## 9. MCP Server (`biotopo-studio`) for AI Agents

BIOTOP ships a **Model Context Protocol (`stdio`)** server in [`biotopo/mcp_server.py`](../biotopo/mcp_server.py) communicating with the running backend via `BIOTOPO_STUDIO_URL` (default `http://127.0.0.1:8080`) and supporting `BIOTOPO_API_KEY`.

### Example MCP Client Config (`mcpServers`)
```json
{
  "mcpServers": {
    "biotopo-studio": {
      "command": "<BIOTOPO_DIR>/.venv/bin/python",
      "args": ["-m", "biotopo.mcp_server"],
      "env": {
        "BIOTOPO_STUDIO_URL": "http://127.0.0.1:8080"
      }
    }
  }
}
```

### Available MCP Tools (39 tools, the most used ones)

0. `biotopo_build_form` — **the main way**: a whole project (`project`) or a correction (`changes`) → generator → a picture, notices and the STL file. Before it `biotopo_get_design_knowledge(task)`, after it `biotopo_final_check`; `biotopo_check_progress` follows or stops a check. As a helper `biotopo_force_sketch`: a preview of the force paths.
1. `biotopo_get_spec_schema` — `BionicSpec` schema in short, materials, printers, presets and inbox status. `part="strokes"` (or another part) gives its full schema, `part="guidelines"` the design prompt, `part="all"` everything (about 100 thousand characters).
2. `biotopo_get_state` — compact or full Studio project state.
3. `biotopo_get_pending_task` — fetches a task dispatched from the Web UI to Antigravity.
4. `biotopo_complete_pending_task` — marks the active inbox task complete.
5. `biotopo_submit_critic_review` — submits structured Critic feedback (`score_0_10`, `approved`, `defects`, `concrete_fix_instructions`).
6. `biotopo_critique_current_model` — runs an external Critic on the current model.
7. `biotopo_list_references` — lists uploaded reference photos and video frames.
8. `biotopo_export_exchange_bundle` — exports a standardized `biotopo.ai_exchange.v1` bundle with state, metrics, validation, and references.
9. `biotopo_validate_spec` — fast pre-flight JSON validation before running FEM.
10. `biotopo_apply_spec` — applies a full `BionicSpec` and runs stages `1..stop_at_stage`.
11. `biotopo_patch_spec` — surgical modification of the active model (`upsert_strokes`, `upsert_zones`, etc.); also returns `preflight_validation` (`is_valid`, `errors`, `warnings`).
12. `biotopo_render_preview` — renders a 4-view PNG and returns it directly to the agent for visual inspection.
13. `biotopo_run_iterative_job` — runs the `Generate → Critique → Refine` loop on the selected Studio provider.
14. `biotopo_load_preset` — loads a built-in preset up to stage `1..4`.
15. `biotopo_scale_layout` — scales the model in Stage 1 while preserving bolt hole diameters.
16. `biotopo_run_stage` — runs a chosen stage `1..4`; for `stage=4`, supports optional printer bed splitting (`split_for_bed`, `add_dowel_pins`, `printer_profile`, `split_mode` = `"auto" | "manual" | "mix"`, `mix_styles`, `allow_substitute`, `split_style` = `"bio_wave_2d" | "organic_dovetail" | "cranial_suture" | "scarf_wave" | "flat"`, `seam_clearance_mm` (left out: the program picks), `seam_look` = `"visible" | "hidden"`, `bone_core` = `true | {strength, ...}`, `stress_guided` = `True`).
17. `biotopo_export_cad` — exports to FreeCAD (`.FCStd`/`.STEP`) or Blender (`.blend`).
18. `biotopo_get_design_knowledge` — method, procedure and the cards for the task.
19. `biotopo_final_check` — finished-body check of the current model.
20. `biotopo_check_body` — the same check for a body made by your own code (file path, supports, loads).
21. `biotopo_show_view` — sets the view in the open window and returns its picture.
22. `biotopo_propose_cuts` — where the program would divide the body and why, with a picture, before it divides anything.
22. `biotopo_split_progress` — result or progress of a split started by `biotopo_run_stage(4, ...)`; `cancel=true` stops it.
22. `biotopo_check_split` — checks parts divided by your own code against the open body.
23. `biotopo_strengthen` — rounds in which the program itself thickens the weakest parts, slims those with much to spare and checks again; the best body stays (`POST /api/rounds`).
23. `biotopo_concept_start`, `biotopo_concept_step` — design procedure with gates, ending with a concept card.

---

## 10. Integration Examples (curl, Node.js, FreeCAD, Blender)

### Bash / `curl` (full script: [`examples/api_client_curl.sh`](../examples/api_client_curl.sh))
```bash
# 1. Check server health
curl -fsS http://127.0.0.1:8080/api/health

# 2. Run pipeline and render 4 views
curl -fsS -X POST http://127.0.0.1:8080/api/pipeline/run \
  -H "Content-Type: application/json" \
  -d '{"preset_id":"femur_cantilever","target_size_mm":[140,44,76],"stop_at_stage":4,"render_preview":true}'

# 3. Download STL
curl -fsS http://127.0.0.1:8080/api/download/stl -o model.stl
```

### Node.js 18+ (`fetch`, zero external dependencies — [`examples/api_client_node.mjs`](../examples/api_client_node.mjs))
```bash
node examples/api_client_node.mjs
```

### FreeCAD and Blender
- **FreeCAD:** When Studio starts, it automatically installs `~/.local/share/FreeCAD/Macro/BioTopo_Studio.FCMacro` which fetches the current STL via `GET /api/state`. Externally, you can also download B-Rep interfaces via `GET /api/download/step` or `POST /api/open_freecad?launch_gui=false`.
- **Blender 4.2:** The bridge in [`biotopo/bridges/blender_bridge.py`](../biotopo/bridges/blender_bridge.py) builds a `.blend` scene (`GET /api/download/blend`) and embeds a *BioTop AI* panel that syncs meshes via `GET /api/state`.

---

> See also: [User Guide (EN)](USER_GUIDE_EN.md) | [AI Assistants & OpenClaw Guide (EN)](AI_ASSISTANTS_GUIDE_EN.md) | [Instrukcja Klienta API (PL)](INSTRUKCJA_KLIENTA_API.md) | [Swagger UI (`/docs`)](/docs) | [Examples (`examples/`)](../examples/)
