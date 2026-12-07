#!/usr/bin/env bash
set -euo pipefail

# Przykładowy klient powłoki (curl) dla REST API BIOTOP (bez zależności od Pythona)
BASE_URL="${BIOTOPO_STUDIO_URL:-http://127.0.0.1:8080}"
OUT_DIR="${1:-./workspace/outputs/api_demo}"
mkdir -p "$OUT_DIR"

AUTH_HEADER=()
if [ -n "${BIOTOPO_API_KEY:-}" ]; then
  AUTH_HEADER=(-H "X-API-Key: ${BIOTOPO_API_KEY}")
fi

echo "1) Health check ($BASE_URL/api/health)..."
curl -fsS "${BASE_URL}/api/health"
echo ""

echo "2) Ładowanie presetu femur_cantilever do Etapu 1..."
curl -fsS -X POST "${AUTH_HEADER[@]}" "${BASE_URL}/api/preset/femur_cantilever?stop_at_stage=1" >/dev/null

echo "3) Korekta (patch) i uruchomienie pełnego potoku /api/pipeline/run..."
curl -fsS -X POST "${AUTH_HEADER[@]}" \
  -H "Content-Type: application/json" \
  -d '{
    "patch": {
      "project_name": "Curl_API_Bracket",
      "bionic": {"bio_pattern": "gyroid", "mesh_quality": "draft"}
    },
    "target_size_mm": [130, 44, 72],
    "stop_at_stage": 4,
    "render_preview": true
  }' \
  "${BASE_URL}/api/pipeline/run" > "${OUT_DIR}/curl_pipeline_result.json"

echo "4) Pobieranie STL oraz podglądu 4-rzutowego PNG..."
curl -fsS "${AUTH_HEADER[@]}" "${BASE_URL}/api/download/stl" -o "${OUT_DIR}/curl_bracket.stl"
PREVIEW_URL=$(grep -o '"/outputs/renders/[^"]*"' "${OUT_DIR}/curl_pipeline_result.json" | head -n1 | tr -d '"')
if [ -n "$PREVIEW_URL" ]; then
  curl -fsS "${AUTH_HEADER[@]}" "${BASE_URL}${PREVIEW_URL}" -o "${OUT_DIR}/curl_preview.png"
fi

echo "Gotowe! Wyniki zapisano w: ${OUT_DIR}"
