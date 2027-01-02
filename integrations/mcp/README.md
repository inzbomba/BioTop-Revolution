# BioTop Studio — MCP 2.0 & MCP App Integration

This directory holds ready-to-use manifests for connecting **BioTop Studio** to MCP 2.0 clients (**Google Antigravity**, **Claude Desktop / Claude Code**, **Smithery.ai**, **Glama.ai**, and the official **Anthropic MCP Registry**).

## 1. Local `stdio` mode (default)

```bash
python -m biotopo.mcp_server
```

## 2. Remote Streamable HTTP mode (`/mcp`)

```bash
BIOTOPO_MCP_TOKEN="change-me-strong-token" \
  python -m biotopo.mcp_server --transport streamable-http --host 127.0.0.1 --port 8082 --path /mcp
```

- Health check (no auth required): `GET http://127.0.0.1:8082/health`
- MCP endpoint: `POST/GET http://127.0.0.1:8082/mcp` (requires `Authorization: Bearer <BIOTOPO_MCP_TOKEN>` when the env var is set)
- Without `BIOTOPO_MCP_TOKEN` the server listens on this computer only: another `--host` is refused at the start. The same holds for the older `--transport sse` (`/sse`), which asks for the same token.
- Stateless mode (for serverless / horizontal deployments): add `--stateless`

## 3. MCP 2.0 Primitives Exposed

- **Tools (39 total, with `ToolAnnotations`)**: 37 knowledge/generator/pipeline/critic/DfAM/CAD tools (design with `biotopo_get_design_knowledge`, build and correct with `biotopo_build_form`) + `biotopo_open_3d_viewer` (MCP App launcher) + `biotopo_viewer_get_mesh` (`visibility: ["app"]`).
- **Resources (8 total)**:
  - `biotopo://state` (`application/json`)
  - `biotopo://metrics` (`application/json`)
  - `biotopo://spec` (`application/json`)
  - `biotopo://materials` (`application/json`)
  - `biotopo://presets` (`application/json`)
  - `biotopo://design-knowledge` (`text/markdown`)
  - `biotopo://stl` (`model/stl`)
  - `ui://biotopo/viewer.html` (`text/html;profile=mcp-app`) — self-contained WebGL 3D Viewer with CT Scan clipping plane, RTG Fresnel mode, Wireframe mode, and Wolff stress trajectories.
- **Prompts (3 total)**:
  - `zero_bias_architect`
  - `dfam_critic`
  - `keystone_bridge`

## 4. Antigravity Plugin Template

Copy `integrations/antigravity/` to `~/.gemini/config/plugins/biotopo-studio/` and adjust `mcp_config.json`: use the Python from the BioTop `.venv`, add `"PYTHONPATH": "<BioTop app folder>"` to `env`, and set `BIOTOPO_STUDIO_URL`. The easiest way is to copy the ready config from **Connect AI** in the Studio, which fills in all paths.

For rapid UI iteration on the 3D viewer HTML without restarting the MCP server, set:

```bash
BIOTOPO_MCP_APP_HTML=/path/to/biotopo/mcp_apps/viewer.html
```

## 5. Registry Submission Checklist

- **Official MCP Registry**: use `integrations/mcp/server.json`
- **Smithery.ai**: use `integrations/mcp/smithery.yaml`
- **Glama.ai**: point to `https://github.com/inzbomba/BioTop-Revolution`
