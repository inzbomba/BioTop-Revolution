# Security Policy / Polityka Bezpieczeństwa

## Architecture & Local-First Design

**BIOTOP / BioTop Studio** is designed as a **local-first** computational morphogenesis and CAD/DfAM studio:
- By default, the Web UI and FastAPI server bind to loopback (`127.0.0.1:8080`).
- No telemetry or background analytics are sent from the application.
- Cloud AI integrations (Gemini, Anthropic, OpenAI) are strictly opt-in via environment variables (see `.env.example`) and are never required for the deterministic local FEM/SKO/SDF/DfAM pipeline.
- Runtime outputs, logs, and AI reference uploads stay isolated inside `workspace/` (untracked in Git except `workspace/.gitkeep`).

---

## Authentication (`BIOTOPO_API_KEY`) & Network Hardening

If you expose the API beyond localhost or share it with external tools/agents:
1. Set `BIOTOPO_API_KEY` in your `.env` file (never commit `.env`).
2. When `BIOTOPO_API_KEY` is non-empty, `biotopo/web/app.py` enforces constant-time verification (`hmac.compare_digest`) across:
   - `/api/*` (except `/api/health`)
   - `/outputs` and `/outputs/*`
   - `/ai_references` and `/ai_references/*`
   - `/docs`, `/redoc`, and `/openapi.json`
3. Clients must provide the key via `X-API-Key`, `Authorization: Bearer <key>`, or `?api_key=<key>`.
4. Restrict cross-origin browser access with `BIOTOPO_CORS_ORIGINS` (defaults to local loopback origins).
5. Without a key the server answers only under IP addresses, `localhost` and home-network names, which stops DNS rebinding. Add your own domain with `BIOTOPO_ALLOWED_HOSTS`.

---

## Path Traversal & Export Safety

- Reference media paths are validated using resolved path containment (`Path.resolve().relative_to(REFERENCES_DIR.resolve())`) before generating public URLs.
- Download endpoints (`/api/download/{fmt}`) use a strict format allowlist (`stl`, `obj`, `ply`, `step`, `blend`, `field_npz`, `wolff_json`, `organ_recipe_zip`, `calibration_coupons_stl`, `split_zip`, `formwork_zip`) and sanitize filenames via `_safe_download_stem`.
- Never run the studio bound to `0.0.0.0` on untrusted networks without `BIOTOPO_API_KEY` enabled and TLS termination in front of it.

---

## Reporting a Vulnerability / Zgłaszanie podatności

**Please do NOT disclose security vulnerabilities in public GitHub Issues or Pull Requests.**

If you discover a security issue (path traversal, auth bypass, unsafe deserialization, RCE in CAD bridges, or secret exposure):
- Contact the author privately through the official project channels at **[QuantumIdea.pl](https://quantumidea.pl)** or **[QuantumIdea.tech](https://quantumidea.tech)**.
- Include reproduction steps, affected component/version, and potential impact.
- We will acknowledge receipt and coordinate remediation before public disclosure.
