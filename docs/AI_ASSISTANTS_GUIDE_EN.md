# AI Assistants & Data Exchange Guide — BIOTOP (`biotopo.ai_exchange.v1`)

**BIOTOP (BioTop Studio)** provides a standardized, bidirectional data exchange protocol for external AI assistants and agents — including **OpenClaw**, **Antigravity IDE**, **Claude Desktop / Claude Code**, **Cursor / Windsurf**, browser chats (**ChatGPT**, **Grok**, **Claude Web**), and custom automation pipelines (**n8n**, **Make**, CLI scripts).

---

## Table of Contents

1. [Architecture of the `biotopo.ai_exchange.v1` Protocol](#1-architecture-of-the-biotopoai_exchangev1-protocol)
2. [OpenClaw Integration (Skill + CLI + REST API + MCP)](#2-openclaw-integration-skill--cli--rest-api--mcp)
3. [Antigravity IDE Integration (`biotopo-studio` MCP & Critic Mode)](#3-antigravity-ide-integration-biotopo-studio-mcp--critic-mode)
4. [Claude Desktop / Claude Code / Cursor / Windsurf Integration](#4-claude-desktop--claude-code--cursor--windsurf-integration)
5. [Web Chat Integration (ChatGPT / Grok / Claude Web)](#5-web-chat-integration-chatgpt--grok--claude-web)
6. [Shared AI Task Inbox (`workspace/ai_inbox`)](#6-shared-ai-task-inbox-workspaceai_inbox)
7. [MorfoPilot / Prompt Director & Conversational Parameter Assistant (`/api/ai/assistant/*`)](#7-morfopilot--prompt-director--conversational-parameter-assistant-apiaiassistant)
8. [AI Exchange Endpoint Reference & Security Headers](#8-ai-exchange-endpoint-reference--security-headers)

---

## 1. Architecture of the `biotopo.ai_exchange.v1` Protocol

Any AI assistant can connect to a running BioTop Studio server (`http://127.0.0.1:8080`) through four equivalent interfaces:

1. **HTTP REST (`biotopo.ai_exchange.v1`):** standardized JSON bundle combining project state, full `BionicSpec`, 3D FEM and DfAM metrics, validation report, STL/STEP/PLY/ZIP download links, optional `base64` 4-view PNG preview, and uploaded references.
2. **Remote CLI (`./biotop_cli.sh exchange ...`):** shell-agent friendly interface (ideal for **OpenClaw** or bash scripts) with `--json` output.
3. **MCP Server (`stdio`):** `.venv/bin/python -m biotopo.mcp_server` (30 native tools including direct PNG image returns for multimodal agents).
4. **Auto-Discovery (`/llms.txt` and `/api/ai/exchange/manifest`):** entry points enabling agents to discover endpoints, the coordinate system rule, and supported import modes automatically.

> **Critical Coordinate System Rule:**
> Units are always **millimeters (`mm`)**, and the origin **`(0, 0, 0)`** is always at the geometric center of `bounding_box_mm = [bx, by, bz]`. All `zones[].center` and `strokes[].points[]` coordinates must lie within `[-bx/2..bx/2, -by/2..by/2, -bz/2..bz/2]`.

### Provider Execution Metadata (`AIRouter.get_status()` / `GET /api/catalog`)
The backend reports honest runtime execution status for each AI provider via:
- **`execution_mode`**: `"direct_cli"` (active CLI/SDK, e.g. `claude_cli`, `gemini_cli`, or `antigravity_mcp` when `agy`/SDK is detected), `"ide_hint_only"` (IDE inbox for `antigravity_mcp` without direct CLI/SDK), `"local_gpu"` (`ollama_local`), `"direct_api"` (API key set), `"missing_api_key"` (required key missing), `"offline_heuristic"` (`heuristic_bionic`), or `"unavailable"`.
- **`execution_badge`**: concise UI status label (e.g. `"Wskazówka IDE"`, `"CLI aktywne"`, `"CLI/SDK aktywne"`, `"CLI + API Key"`, `"Brak klucza API"`).
- **`api_key_env`**: required environment variable name (`"GEMINI_API_KEY"`, `"ANTHROPIC_API_KEY"`, `"OPENAI_API_KEY"`) or `null`.

### Local & Remote Access (LAN / VPN / VPS)
- By default, the server listens locally on `http://127.0.0.1:8080` (`./run_studio.sh`).
- To connect an external agent from another machine, start the server with `--host 0.0.0.0 --port 8080` and set `BIOTOPO_API_KEY` (which requires `X-API-Key` or `Authorization: Bearer <key>` on all `/api/*` endpoints except `/api/health`).
- On the remote agent side, set `BIOTOPO_STUDIO_URL=http://<server-host>:8080` and `BIOTOPO_API_KEY=<key>`.

### Project Soul & `design_scope` Modes (`conceptual` vs `print_3d`)
> Full manifesto: [`PROJECT_SOUL_EN.md`](PROJECT_SOUL_EN.md) (`/api/docs/soul?lang=en`)
- **`conceptual` — Prelude to future technologies (zero manufacturing constraints):** never enforce printer bed, nozzle, overhang, CNC, casting, or formwork limitations. Instead of needless monoliths, favor **internal structures** (bone-like trabeculae, TPMS, avian septa, or continuous FGM fields) or a **hollow shell / tube** (matter only on the surface). If the user explicitly requests a solid material (concrete, reinforced concrete, metal), still ignore fabrication hurdles such as *"how to build the formwork"*.
- **`print_3d` — The only mode obeying today's production realities:** enforces printer bed (`printer_bed_mm`), nozzle (`nozzle_mm`), 3D EDT wall audit, overhangs, drain holes, and real casting formwork (`Formwork`).

### Bionic Controls & 3D EDT Wall Audit in Validator and Critic
- **`bionic.bionic_flair`** (`0.0..1.0`, default `0.55`): controls `OrganicStroke` sculptural expressiveness and AI architectural imagination.
- **`bionic.material_purpose`** (`0.0..1.0` or empty): what the material is for. `0` = sparing, `1` = generous for comfort and looks. Sent alone in a correction it moves the thicknesses of the open project; it changes neither the forces nor the required factor. Leave `purpose_base` alone.
- **`OrganicStroke.mode_hint`**: optional per-stroke local construction mode override (e.g. `"solid_shell"` for a seat pad, `"geodesic_diagrid"` or `"ribbed_monocoque"` for a backrest, `"skeletal_truss"` for legs).
- **`bionic.nozzle_mm`** (`0.15..2.0`, default `0.4`) & **3D EDT wall audit**: both pre-flight `validate_bionic_spec` (`/api/ai/validate_spec`) and the Critic loop (`/api/ai/critique`, `critic_context`) inspect `print_report.wall_audit` (`measured_min_wall_mm`, `min_wall_target_mm`, `thin_wall_pct`, `wall_thickness_ok`, `nozzle_mm`).

---

## 2. OpenClaw Integration (Skill + CLI + REST API + MCP)

The repository includes a ready-to-use **OpenClaw** integration bundle under [`integrations/openclaw/`](../integrations/openclaw/):
- [`integrations/openclaw/biotopo-studio/SKILL.md`](../integrations/openclaw/biotopo-studio/SKILL.md) — official skill teaching OpenClaw the full `Generate → Critique → Refine` loop,
- [`integrations/openclaw/install_openclaw_skill.sh`](../integrations/openclaw/install_openclaw_skill.sh) — installer script for local OpenClaw,
- [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json) — optional `biotopo-studio` MCP configuration.

### Step 1: Install the `biotopo-studio` Skill in OpenClaw (or attach MCP)
```bash
./integrations/openclaw/install_openclaw_skill.sh --global --force
openclaw skills info biotopo-studio
openclaw gateway restart   # if the gateway is running in the background
```
Alternatively (or alongside the skill), attach the **MCP (`stdio`)** server from [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json) so OpenClaw can call `biotopo_*` tools directly (including 4-view PNG image inspection). If BIOTOP runs remotely or has auth enabled, set `BIOTOPO_STUDIO_URL` and `BIOTOPO_API_KEY` in OpenClaw's environment.

### Step 2: Quick API Auto-Discovery for OpenClaw
- `GET http://127.0.0.1:8080/llms.txt` — concise endpoint & coordinate map (always open without an API key),
- `GET http://127.0.0.1:8080/api/ai/exchange/manifest` — machine-readable `biotopo.ai_exchange.v1` manifest.

### Step 3: How OpenClaw Exchanges Data with BIOTOP
1. **Read current state & context (CLI or HTTP):**
   ```bash
   ./biotop_cli.sh exchange export --preview --with-schema --out /tmp/biotop_bundle.json
   ```
   Or directly via HTTP with a `base64` 4-view PNG preview (ready to forward to users on Telegram, WhatsApp, or Slack):
   ```bash
   curl -fsS "http://127.0.0.1:8080/api/ai/exchange/bundle?include_spec=true&render_preview=true&include_preview_base64=true"
   ```
2. **Pre-flight validation without mutating server state:**
   ```bash
   ./biotop_cli.sh exchange import /tmp/proposal.json --validate-only --assistant openclaw --json
   ```
3. **Apply a full `BionicSpec` or surgical `patch` and run FEM:**
   ```bash
   ./biotop_cli.sh exchange import /tmp/proposal.json --assistant openclaw --stage 4 --json
   ```
4. **Claim and complete tasks dispatched from the Web UI:**
   ```bash
   ./biotop_cli.sh exchange task-get --claim --assistant openclaw --json
   ./biotop_cli.sh exchange import /tmp/result.json --assistant openclaw --stage 4 --complete-task --notes "SF=2.3, watertight=true"
   ```
5. **Download output artifacts for the user:**
   ```bash
   ./biotop_cli.sh preview --out /tmp/views_4x.png
   ./biotop_cli.sh download stl /tmp/model.stl
   ```

---

## 3. Antigravity IDE Integration (`biotopo-studio` MCP & Critic Mode)

**Antigravity IDE** communicates with BIOTOP via the native MCP server (`biotopo-studio`, 20 tools).

### First connection (once):
1. Start BioTop, open **Who makes it** (the word “Change” beside the name of the AI) and press **Connect** at **Antigravity**.
2. Press **Copy the message** and paste it into the Antigravity chat. The agent adds the `biotopo-studio` MCP server to its configuration.
3. Refresh the list in Antigravity: agent panel → **…** → **MCP Servers** → **Manage MCP Servers**.

### Flow from BioTop Studio UI → Antigravity:
1. In **✨ AI Designer**, choose **Antigravity IDE MCP** (`antigravity_mcp`), describe the part, and click the action button — Studio writes the task to `workspace/ai_inbox/active_task.json` and `active_task.md`.
2. The Antigravity agent fetches the task via `biotopo_get_pending_task()` (or `biotopo_export_exchange_bundle()`), inspects attached photos/video frames via `read_file`, and iterates in a loop:
   - `biotopo_validate_spec` → `biotopo_apply_spec(stop_at_stage=1)` / `biotopo_patch_spec` → `biotopo_run_stage(4, split_for_bed=..., split_mode="auto", stress_guided=True)` → `biotopo_render_preview()` (visual inspection of 4-view PNG via `read_file`).
3. Finally, the agent closes the task with `biotopo_complete_pending_task(status="completed", notes="...")`.

### External Concept Comparison (A/B/C Variant Gallery):
External scripts and agents can call `POST /api/variants/generate` (up to 3 isolated variants under `workspace/outputs/variants/var_<id>/`, auto-rotated on disk to the last 10 batches), inspect results via `GET /api/variants/latest`, and commit the winner via `POST /api/variants/select` (`run_hd=true`) without mutating active `STATE` during exploration.

### Mixed Mode (External Builder + Antigravity as Critic):
When you pick e.g. `claude_cli` or `gemini_api` as the Builder and **Antigravity Pro / Flash** as the **Critic Role**, the backend renders 4-view PNGs and enqueues a task with `task_type == "critic_review"` and `critic_context`. Antigravity evaluates the image and unblocks the next iteration via `biotopo_submit_critic_review(...)`.

---

### Start here: you design, the generator makes the body (v1.6)

The agent gets the same design prompt as the AI on the screen of the program and hands over a body made by the generator.

1. `biotopo_get_design_knowledge(task="the user's request")`: the design prompt, the method and the rules that match the task. REST: `GET /api/ai/knowledge?task=…&prompt=1`.
   Goals of the user are optional (`priorities`): `daylight`, `water_snow_runoff`, `easy_cleaning`, `simple_smooth`, `low_material`. Give only those the user named or ticked; without them the prompt stays unchanged.
2. Think how the forces reach the ground, derive the whole form from it and write the project. The character of the form follows from the words of the user. `biotopo_build_form(project={…})` returns a picture, notices and the STL file (`body_file`). REST: `POST /api/ai/exchange/import` with `spec` and `stop_at_stage: 3`.
   Write the forces in words to `loads.forces` too, e.g. `{"id": "F1", "label": {"pl": "Książki", "en": "Books"}, "value": 40, "unit": "kg", "direction": "down", "why": {"pl": "…", "en": "…"}, "source": "assumed", "carried_by": ["shelf_load"]}`. `source`: `described` = a number of the user, `assumed` = your assumption. This entry loads nothing by itself: a `load` zone, a plate with `surface_pressure_kpa`, `surface_loads` or `snow_kpa` carries the force. Units: `kg`, `kg/m2`, `N`, `kPa`. A push from every side (`direction: "any_side"`) has `carried_by: []` and is carried by four load cases, `push_x+`, `push_x-`, `push_y+`, `push_y-` with `push_n`. A `point` case has the force `P` alone, without zones, plates and snow. The window and `forces` in the state show beside it what was really computed. A thing that carries nothing (a vase, a sculpture): `loads.carries_nothing: true` and no invented forces; the check then computes its own weight and says so. `POST /api/ai/auto_plan` gives the forces proposed by the AI of the program (`auto_plan.forces`).
3. Look at the picture: the whole, the joints, a detail. Name 1–3 concrete flaws and correct only those: `biotopo_build_form(changes={"upsert_strokes": […], "remove_strokes": […], "bionic": {…}})`. At least one such round.
4. The check of the finished body decides about strength: `biotopo_final_check`. Stresses and deflections come first, then rough buckling with a range; `biotopo_check_progress` brings the rest or stops it. `buckling: "exact"` only when you need it.
   `loads_left_out` in the result are loads that no case has whole, `forces_left_out` are forces of `loads.forces` without a place in the project. While there are any, the verdict is `incomplete`. When you give `zones` in `load_cases`, name the loaded plates, `surface_loads` and `snieg` (the snow) there too. The notice `load_not_computed` has the missing cases in `fix.patch`; `listed_force_not_computed` has `fix` (on top of the thing) and `skip` (switch the force off; REST: `skip: true`).
   `forces_too_small` are forces of the list that were computed with clearly less (over 10%) than the list says, in another direction, with `any_side` not from every side, or with `both: true` only one way. The verdict is `incomplete` then too, e.g. “500 kg on the list, 2 kg computed”. What counts is the largest force acting at one time: `value` × `times`, without a `dynamic_factor` above 1, several forces on one carrier together. The notice `listed_force_smaller` has `fix` (set the force as on the list) and `skip` (correct the list to what was computed). More than the list does not stop the verdict; `forces` in the state shows both numbers.
   `own_weight_missing`: the own weight is switched off (`include_self_weight: false`, `gravity_g: 0`, `self_weight: 0` in every case) and is over 5% of the computed forces. The verdict is `incomplete`; the notice `own_weight_not_computed` adds it with its `fix`. Never switch the own weight off to make a result faster or better.
   The notices `half_load_not_checked` and `side_push_not_checked` say what the verdict leaves out. The ready change is in `fix.patch` (`biotopo_patch_spec`) and keeps the present `load_cases`. REST: `POST /api/notices/fix` with `code`; the force of the push named in `fix.ask` can be changed with `value` (N). The proposed 10% of the weight is a rule of thumb, not a standard: tell the user so.
5. Hand over `body_file` as it is. The project stays in the program and the user can go on changing it.

The generator makes exact things, too: a flat top (`flat_top`), a flat bottom (`flat_base_cut`), a screw hole (an `anchor` zone with `hole_radius`), a free place (`keep_out`), a cut (`cutout`) and sizes in millimetres. A plate (`plate`) ends half its thickness beyond its first and last point: a board 800 mm long and 18 mm thick has them at -391 and 391.

### Helpers: preview of the force paths and the check of a foreign body (v1.6)

- `biotopo_force_sketch(name, surfaces=[…], supports=[…], loads=[…], keep_out=[…])` or `POST /api/sketch` shows in seconds how the forces run. The simplest input: `{"name": "top", "x": [-220, 220], "y": [-220, 220], "z": 500, "total_n": 600}`. The sketch knows bars and flat plates, but no shells, arches or ribs, so it is a hint, not a design and not a skeleton. `biotopo_edit_sketch` changes single limbs, `biotopo_use_sketch` shows it again or checks it roughly.
- `biotopo_check_body` checks a body the user already has: closed surface, units, pieces, then the same finished-body check as for bodies grown here. “Does not hold” is a result, too. For the program such a body is a finished mesh: its ribs and sizes cannot be changed.
- `biotopo_concept_start` and `biotopo_concept_step` lead through steps with proofs and end with a concept card for the client (PL and EN). Every number is marked: computed in BioTop, computed by the agent, or an estimate. A skipped step needs a reason.
- `biotopo_show_view` prepares the view for people in the BioTop window: stresses, section, human figure, exploded elements.

## 4. Claude Desktop / Claude Code / Cursor / Windsurf Integration

Any client supporting **MCP (`stdio`)** can attach BIOTOP with the same entry (ready-made template: [`integrations/openclaw/mcp-config.example.json`](../integrations/openclaw/mcp-config.example.json)):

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
If authentication (`BIOTOPO_API_KEY`) is enabled on the server, add `"BIOTOPO_API_KEY": "your-key"` under `env`. CLI-capable agents (such as Claude Code) can also invoke `./biotop_cli.sh exchange ...` directly.

---

## 5. Web Chat Integration (ChatGPT / Grok / Claude Web)

For browser-only models without local terminal or MCP access:
1. In **✨ AI Designer**, click **`📋 Export / Import JSON (Web Chat / Manual)`**.
2. In the modal you can either:
   - click **`📋 Copy Prompt Bundle`** and paste the formatted instructions + schema into the web chat, or
   - click **`📦 Download AI Bundle (.biotop-exchange.json)`** to save the full `biotopo.ai_exchange.v1` package (spec, FEM/DfAM metrics, validation, schema summary) and upload it as a file to the chat.
3. Paste the AI's reply (raw JSON or a Markdown response containing a ````json ... ```` block) into the lower text area and click **`🚀 Build 3D Model from JSON`**.

---

## 6. Shared AI Task Inbox (`workspace/ai_inbox`)

All entry points (Web UI, `/api/ai/dispatch_antigravity`, `/api/ai/exchange/task`, MCP `biotopo_get_pending_task`, and CLI `exchange task-get`) share an atomically locked inbox:
- `workspace/ai_inbox/active_task.json` — structured task payload (`task_id`, `task_type`, `target_assistant`, `status`, `claimed_by`, `completed_by`, `design_preferences`, `reference_images`, `critic_review`),
- `workspace/ai_inbox/active_task.md` — human-readable prompt package ready for any model.

Thanks to `target_assistant`, `claimed_by`, and `completed_by`, the Web UI live activity panel shows in real time which assistant (`Antigravity`, `openclaw`, etc.) claimed and completed the task.

---

## 7. MorfoPilot / Prompt Director & Conversational Parameter Assistant (`/api/ai/assistant/*`)

In the Web UI, the legacy standalone Parameter Assistant card has been consolidated into **🧬 MorfoPilot AI** (accessible via the **Prompt Director / MorfoPilot Spotlight** bar, the **`🧬 MorfoPilot AI (Ctrl+K)`** header trigger, and FEM/DfAM diagnostic buttons), while the underlying `/api/ai/assistant/*` REST endpoints remain available for tuning dimensions, material, bionic pattern, construction mode, loads, safety factor `SF`, and mesh quality:

- **`GET /api/ai/assistant/providers`** — returns an ordered list of providers with availability and billing tiers (`subscription` for `claude_cli` and `codex_cli`, `local` for `ollama_local`, `paid_api` for `gemini_api`/`claude_api`/`openai_api`, `offline` for `heuristic_assistant`).
- **`POST /api/ai/assistant/chat`** — submits conversation history (`messages`), language (`"pl"` / `"en"`), provider (`provider`, `model`, `effort`), and current slider values (`current_params`). When the answer comes later, it returns `{"ok": true, "pending": true, "request_id": "..."}`. If a provider is unavailable or errors out, it automatically falls back to `heuristic_assistant`.
- **`GET /api/ai/assistant/poll/{request_id}?lang=pl|en`** — polls the result of a turn that returned `pending`.

---

## 8. AI Exchange Endpoint Reference & Security Headers

| Method & Path | Description |
| :--- | :--- |
| `GET /llms.txt` | Concise plain-text API and rule summary for AI agents (always open without `BIOTOPO_API_KEY`). |
| `GET /api/ai/knowledge?task=...&lang=en` | Design knowledge for the task: the method "forces first, shape second" plus at most 3 matching cards. `cards=id,id` picks cards, `cards=all` returns everything. The same text is served by the MCP tool `biotopo_get_design_knowledge`; the source is `biotopo/ai/design_knowledge.py`. |
| `GET /api/ai/exchange/manifest` | Machine-readable JSON manifest (`protocol: "biotopo.ai_exchange.v1"`, endpoints, CLI, MCP, OpenClaw skill). |
| `GET /api/ai/exchange/bundle` | Exports an exchange bundle. Query params: `include_spec`, `render_preview`, `include_preview_base64`, `include_schema_summary`, `include_references`. |
| `POST /api/ai/exchange/import` | Imports `spec`, `patch`, or `raw_text` (extracts JSON even from Markdown responses). Supports `assistant_name`, `stop_at_stage` (`1..4`), `validate_only`, `render_preview`, `include_preview_base64`, `complete_pending_task`, `task_status`, `notes`, `critic_review`, and `strict` (`true` by default on exchange import). |
| `POST /api/import_subscription_json` | Parses raw or Markdown-fenced `BionicSpec` JSON (`json_text`). **Backwards-compatibility note:** defaults to `strict=false` so legacy `.biotop.json` imports still load with warnings; automated clients and bots should pass `strict=true` to reject invalid specs with `HTTP 422`. |
| `POST /api/ai/refine_model` | Targeted refinement (`refine_prompt`, `base_version_id`, `manual_overrides`, `strict`, `stop_at_stage`). `manual_overrides` accepts flat and nested paths (e.g. `bionic.scale_model_mode`, `optimizer.symmetry`), returning `applied_manual_overrides`, `ignored_manual_overrides` (`HTTP 422` when `strict=true`), and `diff` with `stroke_changes` and `zone_changes`. |
| `POST /api/architectural/tree_support` | Synthesizes a 3D graphic-statics equilibrium arboreal support `BionicSpec` + statics audit (`flat_top_roof`, `surface_pressure_kpa`, `scale_model_mode`). |
| `GET/POST /api/plate_stress_map` | Generates/returns a top-down Von Mises plate stress map PNG/JSON grid and optionally punches low-stress skylights (`cut_skylights`, `stress_threshold_mpa`, `max_area_pct`, `recalculate`). |
| `GET /api/download/skeleton_json` | Exports the `biotopo.skeleton.v1` JSON curve/node graph (`latest_skeleton.json`) with sampled curves and clustered nodes. |
| `POST /api/ai/exchange/task` | Enqueues a task in the shared AI inbox (`target_assistant`: `"openclaw"`, `"antigravity"`, `"any"`, etc.). |
| `GET /api/ai/exchange/task` | Reads the active task (`?claim=true&assistant=openclaw` marks it `in_progress`). |
| `POST /api/ai/exchange/task/complete` | Marks the active inbox task complete (with optional `critic_review` and `assistant_name`). |
| `GET /api/ai/assistant/providers` | Lists Conversational Parameter Assistant providers. |
| `POST /api/ai/assistant/chat` | Runs a conversational parameter-tuning turn (an answer at once, or `pending`). |
| `GET /api/ai/assistant/poll/{request_id}` | Polls the result of a turn that returned `pending`. |
| `POST /api/variants/generate` / `GET /api/variants/latest` / `POST /api/variants/select` | Isolated generation of up to 3 A/B/C variants (`workspace/outputs/variants/var_*`, rotated to last 10 batches), metric inspection, and promotion of the winning variant to HD Stage 4. |
| `POST /api/project/clear` | Resets the active model, mesh, FEM cache, and variants in the current session. |
| `POST /api/ai/antigravity/launch` | Launches a new Antigravity conversation via `ConversationService/CreateConversation` (requires `ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN`). |
| `GET /api/docs/ai-assistants?lang=pl\|en&download=0\|1` | Returns this guide in Markdown; `download=1` triggers a file download (also available in `/help` via the **⬇️ Download (.md)** button). |

### Tracking & Authentication Headers
- **Authentication (when `BIOTOPO_API_KEY` is set):** `X-API-Key: <key>` or `Authorization: Bearer <key>` (applies to all `/api/*` except `/api/health`; `/llms.txt` and `/help` remain open).
- **Client attribution in activity log:** `X-Biotopo-Client` (e.g. `openclaw`, `antigravity_mcp`) and `X-Biotopo-Tool`.

---

> See also: [User Guide (EN)](USER_GUIDE_EN.md) | [API Client Guide (EN)](API_CLIENT_GUIDE_EN.md) | [Instrukcja Asystentów AI (PL)](INSTRUKCJA_ASYSTENTOW_AI.md) | [Swagger UI (`/docs`)](/docs)
