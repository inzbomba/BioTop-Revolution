#!/usr/bin/env node
/**
 * Przykładowy klient Node.js (Node 18+ wbudowany fetch, zero zewnętrznych pakietów)
 * sterujący serwerem BIOTOP przez REST API.
 */

import fs from "node:fs";
import path from "node:path";

const BASE_URL = (process.env.BIOTOPO_STUDIO_URL || "http://127.0.0.1:8080").replace(/\/+$/, "");
const API_KEY = (process.env.BIOTOPO_API_KEY || "").trim();
const OUT_DIR = path.resolve("./workspace/outputs/api_demo");

function headers(extra = {}) {
  const h = { ...extra };
  if (API_KEY) {
    h["X-API-Key"] = API_KEY;
  }
  return h;
}

async function apiJson(route, options = {}) {
  const resp = await fetch(`${BASE_URL}${route}`, {
    ...options,
    headers: headers(options.headers || {}),
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`HTTP ${resp.status} dla ${route}: ${text}`);
  }
  return resp.json();
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });

  const health = await apiJson("/api/health");
  console.log("[1/3] Status serwera:", health.status, "| Wersja:", health.version, "| Projekt:", health.project_name);

  const runRes = await apiJson("/api/pipeline/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      preset_id: "arboreal_drone_mount",
      patch: {
        project_name: "Node_Drone_Mount",
        bionic: { mesh_quality: "draft" },
      },
      stop_at_stage: 4,
      render_preview: true,
    }),
  });

  console.log(
    `[2/3] Zakończono Etap ${runRes.active_stage}: SF=${runRes.solver_meta?.safety_factor}, ` +
      `watertight=${runRes.print_report?.is_watertight}, masa=${runRes.print_report?.selected_mass_g} g`
  );

  const stlResp = await fetch(`${BASE_URL}${runRes.downloads.stl}`, { headers: headers() });
  if (!stlResp.ok) {
    throw new Error(`Nie udało się pobrać STL: HTTP ${stlResp.status}`);
  }
  const stlBuf = Buffer.from(await stlResp.arrayBuffer());
  const stlPath = path.join(OUT_DIR, "node_drone_mount.stl");
  fs.writeFileSync(stlPath, stlBuf);
  console.log(`[3/3] Zapisano plik STL: ${stlPath} (${stlBuf.length} B)`);
}

main().catch((err) => {
  console.error("Błąd klienta Node.js BIOTOP:", err);
  process.exit(1);
});
