# AI Assistants & Data Exchange Guide — BIOTOP (`biotopo.ai_exchange.v1`)

**BIOTOP (BioTop Studio)** provides a standardized, bidirectional data exchange protocol for external AI assistants and agents — including **OpenClaw**, **Antigravity IDE**, **Claude Desktop / Claude Code**, **Cursor / Windsurf**, browser chats (**ChatGPT**, **SuperGrok**, **Claude Web**), and custom automation pipelines (**n8n**, **Make**, CLI scripts).

---

## Table of Contents

1. [Architecture of the `biotopo.ai_exchange.v1` Protocol](#1-architecture-of-the-biotopoai_exchangev1-protocol)
2. [OpenClaw Integration (Skill + CLI + REST API + MCP)](#2-openclaw-integration-skill--cli--rest-api--mcp)
3. [Antigravity IDE Integration (`biotopo-studio` MCP & Critic Mode)](#3-antigravity-ide-integration-biotopo-studio-mcp--critic-mode)
4. [Claude Desktop / Claude Code / Cursor / Windsurf Integration](#4-claude-desktop--claude-code--cursor--windsurf-integration)
5. [Web Chat Integration (ChatGPT / SuperGrok / Claude Web)](#5-web-chat-integration-chatgpt--supergrok--claude-web)
6. [Shared AI Task Inbox (`workspace/ai_inbox`)](#6-shared-ai-task-inbox-workspaceai_inbox)
7. [MorfoPilot / Prompt Director & Conversational Parameter Assistant (`/api/ai/assistant/*` & Grok Bot Bridge)](#7-morfopilot--prompt-director--conversational-parameter-assistant-apiaiassistant--grok-bot-bridge)
8. [AI Exchange Endpoint Reference & Security Headers](#8-ai-exchange-endpoint-reference--security-headers)

---

## 1. Architecture of the `biotopo.ai_exchange.v1` Protocol

Any AI assistant can connect to a running BioTop Studio server (`http://127.0.0.1:8080`) through four equivalent interfaces:

1. **HTTP REST (`biotopo.ai_exchange.v1`):** standardized JSON bundle combining project state, full `BionicSpec`, 3D FEM and DfAM metrics, validation report, STL/STEP/PLY/ZIP download links, optional `base64` 4-view PNG preview, and uploaded references.
2. **Remote CLI (`./biotop_cli.sh exchange ...`):** shell-agent friendly interface (ideal for **OpenClaw** or bash scripts) with `--json` output.
3. **MCP Server (`stdio`):** `.venv/bin/python -m biotopo.mcp_server` (20 native tools including direct PNG image returns for multimodal agents).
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
1. Start BioTop and click **🤖 Connect AI**.
2. Click **📋 Copy prompt** and paste it into the Antigravity chat. The agent adds the `biotopo-studio` MCP server to its configuration.
3. Refresh the list in Antigravity: agent panel → **…** → **MCP Servers** → **Manage MCP Servers**.

### Flow from BioTop Studio UI → Antigravity:
1. In **✨ AI Designer**, choose **Antigravity IDE MCP** (`antigravity_mcp`), describe the part, and click the action button — Studio writes the task to `workspace/ai_inbox/active_task.json` and `active_task.md`.
2. The Antigravity agent fetches the task via `biotopo_get_pending_task()` (or `biotopo_export_exchange_bundle()`), inspects attached photos/video frames via `read_file`, and iterates in a loop:
   - `biotopo_validate_spec` → `biotopo_apply_spec(stop_at_stage=1)` / `biotopo_patch_spec` → `biotopo_run_stage(4, split_for_bed=..., split_style="bio_wave_2d", seam_clearance_mm=0.20, stress_guided=True)` → `biotopo_render_preview()` (visual inspection of 4-view PNG via `read_file`).
3. Finally, the agent closes the task with `biotopo_complete_pending_task(status="completed", notes="...")`.

### External Concept Comparison (A/B/C Variant Gallery):
External scripts and agents can call `POST /api/variants/generate` (up to 3 isolated variants under `workspace/outputs/variants/var_<id>/`, auto-rotated on disk to the last 10 batches), inspect results via `GET /api/variants/latest`, and commit the winner via `POST /api/variants/select` (`run_hd=true`) without mutating active `STATE` during exploration.

### Mixed Mode (External Builder + Antigravity as Critic):
When you pick e.g. `claude_cli` or `gemini_api` as the Builder and **Antigravity Pro / Flash** as the **Critic Role**, the backend renders 4-view PNGs and enqueues a task with `task_type == "critic_review"` and `critic_context`. Antigravity evaluates the image and unblocks the next iteration via `biotopo_submit_critic_review(...)`.

---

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

## 5. Web Chat Integration (ChatGPT / SuperGrok / Claude Web)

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

## 7. MorfoPilot / Prompt Director & Conversational Parameter Assistant (`/api/ai/assistant/*` & Grok Bot Bridge)

In the Web UI, the legacy standalone Parameter Assistant card has been consolidated into **🧬 MorfoPilot AI** (accessible via the **Prompt Director / MorfoPilot Spotlight** bar, the **`🧬 MorfoPilot AI (Ctrl+K)`** header trigger, and FEM/DfAM diagnostic buttons), while the underlying `/api/ai/assistant/*` REST endpoints remain available for tuning dimensions, material, bionic pattern, construction mode, loads, safety factor `SF`, and mesh quality:

- **`GET /api/ai/assistant/providers`** — returns an ordered list of providers with availability and billing tiers (`subscription` for `claude_cli` and `grok_bridge`, `local` for `ollama_local`, `paid_api` for `gemini_api`/`claude_api`/`openai_api`, `offline` for `heuristic_assistant`).
- **`POST /api/ai/assistant/chat`** — submits conversation history (`messages`), language (`"pl"` / `"en"`), provider (`provider`, `model`, `effort`), and current slider values (`current_params`). For `grok_bridge`, it dispatches a request via the file bridge and returns `{"ok": true, "pending": true, "request_id": "..."}`. If a provider is unavailable or errors out, it automatically falls back to `heuristic_assistant`.
- **`GET /api/ai/assistant/poll/{request_id}?lang=pl|en`** — polls the asynchronous result for `grok_bridge`.


---

## 8. AI Exchange Endpoint Reference & Security Headers

| Method & Path | Description |
| :--- | :--- |
| `GET /llms.txt` | Concise plain-text API and rule summary for AI agents (always open without `BIOTOPO_API_KEY`). |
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
| `GET /api/ai/assistant/providers` | Lists Conversational Parameter Assistant providers and Grok Bot bridge status. |
| `POST /api/ai/assistant/chat` | Runs a conversational parameter-tuning turn (sync, or async for `grok_bridge`). |
| `GET /api/ai/assistant/poll/{request_id}` | Polls asynchronous `grok_bridge` assistant result. |
| `POST /api/variants/generate` / `GET /api/variants/latest` / `POST /api/variants/select` | Isolated generation of up to 3 A/B/C variants (`workspace/outputs/variants/var_*`, rotated to last 10 batches), metric inspection, and promotion of the winning variant to HD Stage 4. |
| `POST /api/project/clear` | Resets the active model, mesh, FEM cache, and variants in the current session. |
| `POST /api/ai/antigravity/launch` | Launches a new Antigravity conversation via `ConversationService/CreateConversation` (requires `ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN`). |
| `GET /api/docs/ai-assistants?lang=pl\|en&download=0\|1` | Returns this guide in Markdown; `download=1` triggers a file download (also available in `/help` via the **⬇️ Download (.md)** button). |

### Tracking & Authentication Headers
- **Authentication (when `BIOTOPO_API_KEY` is set):** `X-API-Key: <key>` or `Authorization: Bearer <key>` (applies to all `/api/*` except `/api/health`; `/llms.txt` and `/help` remain open).
- **Client attribution in activity log:** `X-Biotopo-Client` (e.g. `openclaw`, `antigravity_mcp`) and `X-Biotopo-Tool`.

---

> See also: [User Guide (EN)](USER_GUIDE_EN.md) | [API Client Guide (EN)](API_CLIENT_GUIDE_EN.md) | [Instrukcja Asystentów AI (PL)](INSTRUKCJA_ASYSTENTOW_AI.md) | [Swagger UI (`/docs`)](/docs)
