/**
 * BioTop Morphogenesis Lab 3D & Interactive Controller:
 * - 3D Wolff Principal Stress Lines (tension #f59e0b, compression #06b6d4)
 * - Morphogenesis Growth Timeline (InstancedMesh evolving voxel scrub & playback)
 * - Direct 3D Physics Gizmos (pure Three.js Raycaster + Plane drag handles)
 * - Turntable & Specimen Showcase (controls.autoRotate + /api/specimen_report)
 * - 2-Variant Breeding (#variantsGalleryGrid .chk-breed-variant -> /api/variants/breed)
 * - Reality Bridge Calibration (coupons STL download + /api/printer_profiles/{id}/calibrate)
 *
 * Coordinate convention: strictly Z-up (matching studio_app.js mainMesh & interfacesGroup).
 */

import * as THREE from 'three';

const WOLFF_TENSION_COLOR = 0xf59e0b;
const WOLFF_COMPRESSION_COLOR = 0x06b6d4;
const UP_Y = new THREE.Vector3(0, 1, 0);

const ROLE_COLORS = {
  anchor: 0x10b981,
  ground_contact: 0x06b6d4,
  load: 0xf59e0b,
  keep_out: 0xef4444,
  solid_body: 0x14b8a6,
  room_cavity: 0x38bdf8,
  opening: 0xa78bfa,
};

function defaultEscapeHtml(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function roundTo(v, decimals = 2) {
  const factor = Math.pow(10, decimals);
  return Math.round(v * factor) / factor;
}

function disposeObject3D(obj) {
  if (!obj) return;
  obj.traverse((child) => {
    if (child.geometry && typeof child.geometry.dispose === 'function') {
      child.geometry.dispose();
    }
    if (child.material) {
      if (Array.isArray(child.material)) {
        child.material.forEach((m) => m && typeof m.dispose === 'function' && m.dispose());
      } else if (typeof child.material.dispose === 'function') {
        child.material.dispose();
      }
    }
  });
}

function disposeGroupChildren(group) {
  if (!group) return;
  while (group.children.length > 0) {
    const child = group.children[0];
    group.remove(child);
    disposeObject3D(child);
  }
}

function orientYUpToDir(obj, unitDir) {
  if (unitDir.y < -0.9999) {
    obj.quaternion.set(1, 0, 0, 0);
  } else {
    obj.quaternion.setFromUnitVectors(UP_Y, unitDir);
  }
}

function isEnglish() {
  return typeof window !== 'undefined' && window.currentLang === 'en';
}

export function createMorphoLabController(ctx = {}) {
  const getScene = () => (typeof ctx.getScene === 'function' ? ctx.getScene() : null);
  const getCamera = () => (typeof ctx.getCamera === 'function' ? ctx.getCamera() : null);
  const getRenderer = () => (typeof ctx.getRenderer === 'function' ? ctx.getRenderer() : null);
  const getControls = () => (typeof ctx.getControls === 'function' ? ctx.getControls() : null);
  const getCurrentState = () => (typeof ctx.getCurrentState === 'function' ? ctx.getCurrentState() : null);
  const escapeHtml = typeof ctx.escapeHtml === 'function' ? ctx.escapeHtml : defaultEscapeHtml;

  const apiFetch = typeof ctx.apiFetch === 'function'
    ? ctx.apiFetch
    : (url, opts) => fetch(url, opts);

  const postJson = typeof ctx.postJson === 'function'
    ? ctx.postJson
    : async (url, payload, fallbackErr = 'Request error') => {
      const res = await apiFetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload !== undefined ? JSON.stringify(payload) : undefined,
      });
      if (!res.ok) {
        const msg = await res.text();
        throw new Error(`${fallbackErr}: ${msg}`);
      }
      return res.json();
    };

  const notify = (msg, variant = 'ok', durationMs = 4500) => {
    if (typeof ctx.showAgToast === 'function') {
      ctx.showAgToast(msg, variant, durationMs);
    }
  };

  const setLoading = (on, msg = '', sub = '') => {
    if (on && typeof ctx.showLoading === 'function') ctx.showLoading(msg, sub);
    if (!on && typeof ctx.hideLoading === 'function') ctx.hideLoading();
  };

  function getDomainMaxDim() {
    const bb = getCurrentState()?.spec?.bounding_box_mm;
    if (Array.isArray(bb) && bb.length >= 3) {
      return Math.max(Number(bb[0]) || 0, Number(bb[1]) || 0, Number(bb[2]) || 0, 40);
    }
    return 160;
  }

  // =========================================================================
  // 1. 3D WOLFF PRINCIPAL STRESS LINES
  // =========================================================================
  let wolffGroup = null;
  let wolffVisible = false;
  let wolffStateVersion = null;
  let wolffBeadBatches = [];
  let wolffReducedStaticPlaced = false;
  const _wolffBeadPos = new THREE.Vector3();
  const _wolffBeadScale = new THREE.Vector3();
  const _wolffBeadQuat = new THREE.Quaternion();
  const _wolffBeadMat4 = new THREE.Matrix4();

  function ensureWolffGroup() {
    const scene = getScene();
    if (!scene) return null;
    if (!wolffGroup) {
      wolffGroup = new THREE.Group();
      wolffGroup.name = 'morphoWolffLinesGroup';
      wolffGroup.visible = false;
      scene.add(wolffGroup);
    } else if (wolffGroup.parent !== scene) {
      scene.add(wolffGroup);
    }
    return wolffGroup;
  }

  function updateWolffButtonUI() {
    const btn = document.getElementById('btnToggleWolff') || document.getElementById('btnWolffLines');
    if (btn) btn.classList.toggle('btn-active', wolffVisible);
  }

  function clearWolffLines() {
    wolffBeadBatches = [];
    wolffReducedStaticPlaced = false;
    if (wolffGroup) {
      disposeGroupChildren(wolffGroup);
      wolffGroup.visible = false;
    }
    wolffVisible = false;
    wolffStateVersion = null;
    updateWolffButtonUI();
  }

  function updateWolffBeads(elapsedSec = 0) {
    if (!wolffBeadBatches.length) return;
    for (const batch of wolffBeadBatches) {
      const { mesh, tracks, beadsPerCurve } = batch;
      if (!mesh || !tracks.length) continue;
      let idx = 0;
      for (let tIdx = 0; tIdx < tracks.length; tIdx += 1) {
        const tr = tracks[tIdx];
        for (let b = 0; b < beadsPerCurve; b += 1) {
          const rawU = elapsedSec * tr.speed + tr.phase + b / beadsPerCurve;
          const u = ((rawU % 1) + 1) % 1;
          tr.curve.getPointAt(u, _wolffBeadPos);
          const pulse = 0.92 + 0.22 * Math.sin(elapsedSec * 4.5 + tr.phase * Math.PI * 2 + b * Math.PI);
          const r = tr.beadRadius * pulse;
          _wolffBeadScale.set(r, r, r);
          _wolffBeadMat4.compose(_wolffBeadPos, _wolffBeadQuat, _wolffBeadScale);
          mesh.setMatrixAt(idx, _wolffBeadMat4);
          idx += 1;
        }
      }
      mesh.instanceMatrix.needsUpdate = true;
    }
  }

  function renderWolffStreamlines(payload) {
    const group = ensureWolffGroup();
    if (!group) return 0;
    wolffBeadBatches = [];
    wolffReducedStaticPlaced = false;
    disposeGroupChildren(group);

    const lines = Array.isArray(payload?.lines)
      ? payload.lines
      : (Array.isArray(payload?.wolff?.lines) ? payload.wolff.lines : []);

    if (!lines.length) {
      group.visible = false;
      return 0;
    }

    const maxDim = getDomainMaxDim();
    const baseRadius = clamp(maxDim * 0.0052, 0.35, 1.65);

    const mats = {};
    const getMat = (key, factory) => {
      if (!mats[key]) mats[key] = factory();
      return mats[key];
    };

    let renderedCount = 0;
    const tensionTracks = [];
    const compressionTracks = [];

    for (const item of lines) {
      const rawPts = Array.isArray(item?.points) ? item.points : [];
      if (rawPts.length < 2) continue;

      const pts = [];
      for (const p of rawPts) {
        if (!Array.isArray(p) || p.length < 3) continue;
        const v = new THREE.Vector3(Number(p[0]) || 0, Number(p[1]) || 0, Number(p[2]) || 0);
        if (!pts.length || v.distanceToSquared(pts[pts.length - 1]) > 1e-6) {
          pts.push(v);
        }
      }
      if (pts.length < 2) continue;

      const isCompression = String(item?.mode || '').toLowerCase() === 'compression';
      const colorHex = isCompression ? WOLFF_COMPRESSION_COLOR : WOLFF_TENSION_COLOR;
      const tubeMat = getMat(isCompression ? 'compTube' : 'tensTube', () => new THREE.MeshBasicMaterial({
        color: colorHex,
        transparent: true,
        opacity: 0.9,
        toneMapped: false,
      }));
      const lineMat = getMat(isCompression ? 'compLine' : 'tensLine', () => new THREE.LineBasicMaterial({
        color: colorHex,
        transparent: true,
        opacity: 0.92,
      }));

      const stressMag = Math.abs(Number(item?.mean_stress_mpa) || 0);
      const stressScale = stressMag > 0 ? clamp(0.8 + Math.log10(1 + stressMag) * 0.28, 0.8, 1.55) : 1.0;
      const radius = baseRadius * stressScale;

      let curve = null;
      if (pts.length >= 2) {
        curve = new THREE.CatmullRomCurve3(pts);
        const segs = clamp(pts.length * 3, 8, 48);
        try {
          const tubeGeo = new THREE.TubeGeometry(curve, segs, radius, 6, false);
          const tubeMesh = new THREE.Mesh(tubeGeo, tubeMat);
          group.add(tubeMesh);
        } catch (_e) {
          const lineGeo = new THREE.BufferGeometry().setFromPoints(pts);
          group.add(new THREE.Line(lineGeo, lineMat));
        }

        const trackEntry = {
          curve,
          beadRadius: radius * 1.85,
          phase: ((renderedCount * 0.37) % 1),
          speed: (isCompression ? 0.34 : 0.42) + (renderedCount % 4) * 0.03,
        };
        if (isCompression) compressionTracks.push(trackEntry);
        else tensionTracks.push(trackEntry);
      }

      // Direction arrow cone near the tip of the streamline
      const tipPt = pts[pts.length - 1];
      const prevPt = pts[pts.length - 2];
      const tangent = tipPt.clone().sub(prevPt);
      if (tangent.lengthSq() > 1e-8) {
        tangent.normalize();
        const coneR = radius * 2.25;
        const coneH = radius * 4.8;
        const coneGeo = new THREE.ConeGeometry(coneR, coneH, 8);
        const coneMesh = new THREE.Mesh(coneGeo, tubeMat);
        coneMesh.position.copy(tipPt);
        orientYUpToDir(coneMesh, tangent);
        group.add(coneMesh);
      }

      renderedCount += 1;
    }

    const buildPulseBeadMesh = (tracks, baseColorHex) => {
      if (!tracks.length) return;
      const beadsPerCurve = 2;
      const totalCount = tracks.length * beadsPerCurve;
      const beadColor = new THREE.Color(baseColorHex).lerp(new THREE.Color(0xffffff), 0.28);
      const beadGeo = new THREE.SphereGeometry(1, 10, 8);
      const beadMat = new THREE.MeshBasicMaterial({
        color: beadColor,
        transparent: true,
        opacity: 0.96,
        toneMapped: false,
      });
      const instMesh = new THREE.InstancedMesh(beadGeo, beadMat, totalCount);
      instMesh.name = baseColorHex === WOLFF_COMPRESSION_COLOR
        ? 'wolffCompressionPulseBeads'
        : 'wolffTensionPulseBeads';
      instMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      instMesh.frustumCulled = false;
      group.add(instMesh);
      wolffBeadBatches.push({ mesh: instMesh, tracks, beadsPerCurve });
    };

    buildPulseBeadMesh(tensionTracks, WOLFF_TENSION_COLOR);
    buildPulseBeadMesh(compressionTracks, WOLFF_COMPRESSION_COLOR);
    updateWolffBeads(0);

    group.visible = wolffVisible && renderedCount > 0;
    return renderedCount;
  }

  function tick(elapsedSec = 0) {
    if (!wolffVisible || !wolffGroup || !wolffGroup.visible || !wolffBeadBatches.length) return;
    const reduced = typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      if (!wolffReducedStaticPlaced) {
        updateWolffBeads(0.25);
        wolffReducedStaticPlaced = true;
      }
      return;
    }
    wolffReducedStaticPlaced = false;
    updateWolffBeads(Number.isFinite(elapsedSec) ? elapsedSec : 0);
  }

  async function refreshWolffLines() {
    const en = isEnglish();
    try {
      const res = await apiFetch('/api/wolff_lines');
      if (!res.ok) {
        const errTxt = await res.text();
        throw new Error(errTxt || `HTTP ${res.status}`);
      }
      const data = await res.json();
      const count = renderWolffStreamlines(data);
      wolffStateVersion = getCurrentState()?.state_version ?? null;

      const lbl = document.getElementById('lblWolffStats');
      if (lbl) {
        const tCnt = data?.tension_lines ?? 0;
        const cCnt = data?.compression_lines ?? 0;
        const align = data?.mean_alignment_score;
        const alignStr = Number.isFinite(Number(align)) ? ` • align ${Math.round(Number(align) * 100)}%` : '';
        lbl.textContent = en
          ? `${tCnt} tension (amber) / ${cCnt} compression (cyan)${alignStr}`
          : `${tCnt} rozciąg. (bursztyn) / ${cCnt} ścisk. (cyjan)${alignStr}`;
      }

      if (count === 0) {
        wolffVisible = false;
        if (wolffGroup) wolffGroup.visible = false;
        updateWolffButtonUI();
        notify(
          en
            ? 'No Wolff stress lines yet — run 3D FEM (Stage 2+) first.'
            : 'Brak linii naprężeń Wolffa — uruchom najpierw MES 3D (Etap 2+).',
          'warn'
        );
      }
      return data;
    } catch (err) {
      wolffVisible = false;
      if (wolffGroup) wolffGroup.visible = false;
      updateWolffButtonUI();
      notify(
        `${en ? 'Wolff lines unavailable' : 'Brak linii Wolffa'}: ${err?.message || err}`,
        'warn'
      );
      return null;
    }
  }

  const byIdStats = () => document.getElementById('lblWolffStats');
  let statsText = '';
  async function toggleWolffLines(forceState) {
    const next = typeof forceState === 'boolean' ? forceState : !wolffVisible;
    wolffVisible = next;
    updateWolffButtonUI();

    const group = ensureWolffGroup();
    if (!next) {
      if (group) group.visible = false;
      if (byIdStats()) { statsText = byIdStats().textContent; byIdStats().textContent = ''; }      // no numbers about lines that are not shown
      return false;
    }

    const curVer = getCurrentState()?.state_version ?? null;
    if (group && group.children.length > 0 && curVer !== null && curVer === wolffStateVersion) {
      group.visible = true;
      if (byIdStats()) byIdStats().textContent = byIdStats().textContent || statsText;
      return true;
    }

    await refreshWolffLines();
    if (wolffGroup) wolffGroup.visible = wolffVisible && wolffGroup.children.length > 0;
    return wolffVisible;
  }

  // =========================================================================
  // 2. MORPHOGENESIS GROWTH TIMELINE
  // =========================================================================
  let growthGroup = null;
  let growthInstancedMesh = null;
  let growthFrames = [];
  let growthMeta = null;
  let growthVisible = false;
  let growthPlaying = false;
  let growthTimer = null;
  let growthPct = 100;
  let growthFrameIndex = 0;
  let growthStateVersion = null;
  let hiddenMainMeshes = [];

  function ensureGrowthGroup() {
    const scene = getScene();
    if (!scene) return null;
    if (!growthGroup) {
      growthGroup = new THREE.Group();
      growthGroup.name = 'morphoGrowthTimelineGroup';
      growthGroup.visible = false;
      scene.add(growthGroup);
    } else if (growthGroup.parent !== scene) {
      scene.add(growthGroup);
    }
    return growthGroup;
  }

  function setModelMeshesSuppressed(suppress) {
    const scene = getScene();
    if (!scene) return;
    if (suppress) {
      if (hiddenMainMeshes.length > 0) return;
      scene.traverse((obj) => {
        if (obj.isMesh && obj.userData && obj.userData.url && obj.visible) {
          obj.visible = false;
          hiddenMainMeshes.push(obj);
        }
      });
    } else {
      for (const obj of hiddenMainMeshes) {
        if (obj) obj.visible = true;
      }
      hiddenMainMeshes = [];
    }
  }

  function updateGrowthUIButtons() {
    const btnToggle = document.getElementById('btnToggleGrowthTimeline') || document.getElementById('btnGrowthTimeline');
    if (btnToggle) btnToggle.classList.toggle('btn-active', growthVisible);

    const btnPlay = document.getElementById('btnGrowthPlayPause') || document.getElementById('btnPlayPauseGrowth');
    if (btnPlay) {
      btnPlay.textContent = growthPlaying ? '⏸' : '▶';
    }
  }

  function resolveVoxelDims(meta) {
    const vs = meta?.voxel_size_mm ?? meta?.voxel_mm;
    if (Array.isArray(vs) && vs.length >= 3) {
      return [Math.max(0.5, Number(vs[0]) || 3), Math.max(0.5, Number(vs[1]) || 3), Math.max(0.5, Number(vs[2]) || 3)];
    }
    if (Number.isFinite(Number(vs)) && Number(vs) > 0) {
      const s = Number(vs);
      return [s, s, s];
    }
    const dims = meta?.dims;
    const bounds = meta?.bounds_mm;
    if (Array.isArray(dims) && dims.length >= 3 && Array.isArray(bounds) && bounds.length >= 3) {
      const span = (b) => (Array.isArray(b) ? Math.abs((Number(b[1]) || 0) - (Number(b[0]) || 0)) : Math.abs(Number(b) || 0));
      return [
        Math.max(0.5, span(bounds[0]) / Math.max(1, Number(dims[0]) || 1)),
        Math.max(0.5, span(bounds[1]) / Math.max(1, Number(dims[1]) || 1)),
        Math.max(0.5, span(bounds[2]) / Math.max(1, Number(dims[2]) || 1)),
      ];
    }
    const maxDim = getDomainMaxDim();
    const fallback = clamp(maxDim / 28, 1.5, 8.0);
    return [fallback, fallback, fallback];
  }

  function extractFrameVoxels(frame, meta) {
    if (!frame) return [];
    const out = [];

    if (Array.isArray(frame.voxels)) {
      for (const v of frame.voxels) {
        if (Array.isArray(v) && v.length >= 3) {
          out.push({
            x: Number(v[0]) || 0,
            y: Number(v[1]) || 0,
            z: Number(v[2]) || 0,
            d: v.length >= 4 ? clamp(Number(v[3]) || 0, 0.05, 1.0) : 0.85,
          });
        } else if (v && typeof v === 'object') {
          const p = Array.isArray(v.pos) ? v.pos : [v.x, v.y, v.z];
          out.push({
            x: Number(p[0]) || 0,
            y: Number(p[1]) || 0,
            z: Number(p[2]) || 0,
            d: clamp(Number(v.d ?? v.density ?? v.val ?? 0.85), 0.05, 1.0),
          });
        }
      }
      return out;
    }

    const pts = frame.positions || frame.points;
    const dens = frame.densities || frame.values || frame.xphys;
    if (Array.isArray(pts) && pts.length > 0) {
      if (Array.isArray(pts[0])) {
        for (let i = 0; i < pts.length; i += 1) {
          const p = pts[i];
          const d = Array.isArray(dens) ? Number(dens[i] ?? 0.85) : 0.85;
          out.push({ x: Number(p[0]) || 0, y: Number(p[1]) || 0, z: Number(p[2]) || 0, d: clamp(d, 0.05, 1.0) });
        }
      } else {
        for (let i = 0; i + 2 < pts.length; i += 3) {
          const idx = i / 3;
          const d = Array.isArray(dens) ? Number(dens[idx] ?? 0.85) : 0.85;
          out.push({ x: Number(pts[i]) || 0, y: Number(pts[i + 1]) || 0, z: Number(pts[i + 2]) || 0, d: clamp(d, 0.05, 1.0) });
        }
      }
      return out;
    }

    if (Array.isArray(frame.coords) && Array.isArray(meta?.dims) && Array.isArray(meta?.bounds_mm)) {
      const [nx, ny, nz] = meta.dims.map((n) => Math.max(1, Number(n) || 1));
      const [vx, vy, vz] = resolveVoxelDims(meta);
      const minBound = (b) => (Array.isArray(b) ? Number(b[0]) || 0 : -(Number(b) || 0) * 0.5);
      const ox = minBound(meta.bounds_mm[0]);
      const oy = minBound(meta.bounds_mm[1]);
      const oz = minBound(meta.bounds_mm[2]);
      for (let i = 0; i < frame.coords.length; i += 1) {
        const c = frame.coords[i];
        if (!Array.isArray(c) || c.length < 3) continue;
        const d = Array.isArray(dens) ? Number(dens[i] ?? 0.85) : 0.85;
        out.push({
          x: ox + (clamp(Number(c[0]) || 0, 0, nx - 1) + 0.5) * vx,
          y: oy + (clamp(Number(c[1]) || 0, 0, ny - 1) + 0.5) * vy,
          z: oz + (clamp(Number(c[2]) || 0, 0, nz - 1) + 0.5) * vz,
          d: clamp(d, 0.05, 1.0),
        });
      }
    }

    return out;
  }

  function rebuildGrowthInstancedMesh() {
    const group = ensureGrowthGroup();
    if (!group) return;
    disposeGroupChildren(group);
    growthInstancedMesh = null;

    if (!growthFrames.length) return;

    let maxVoxels = 1;
    for (const fr of growthFrames) {
      const list = fr._parsedVoxels || [];
      if (list.length > maxVoxels) maxVoxels = list.length;
    }

    const [vx, vy, vz] = resolveVoxelDims(growthMeta);
    const geo = new THREE.BoxGeometry(vx * 0.9, vy * 0.9, vz * 0.9);
    const mat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.36,
      metalness: 0.08,
      transparent: true,
      opacity: 0.92,
    });

    const mesh = new THREE.InstancedMesh(geo, mat, maxVoxels);
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled = false;

    const initColor = new THREE.Color(0x10b981);
    const initMat = new THREE.Matrix4();
    for (let i = 0; i < maxVoxels; i += 1) {
      mesh.setMatrixAt(i, initMat);
      mesh.setColorAt(i, initColor);
    }
    mesh.count = 0;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;

    growthInstancedMesh = mesh;
    group.add(mesh);
  }

  function renderGrowthFrameAt(frameIdx) {
    if (!growthFrames.length) return;
    const idx = clamp(Math.round(frameIdx), 0, growthFrames.length - 1);
    growthFrameIndex = idx;
    const frame = growthFrames[idx];
    const voxels = frame._parsedVoxels || [];

    if (!growthInstancedMesh) rebuildGrowthInstancedMesh();
    if (growthInstancedMesh) {
      const dummy = new THREE.Object3D();
      const color = new THREE.Color();
      const lowCol = new THREE.Color(0x06b6d4);
      const midCol = new THREE.Color(0x10b981);
      const highCol = new THREE.Color(0xf59e0b);

      const n = Math.min(voxels.length, growthInstancedMesh.instanceMatrix.count);
      for (let i = 0; i < n; i += 1) {
        const v = voxels[i];
        const s = 0.45 + 0.55 * clamp(v.d, 0, 1);
        dummy.position.set(v.x, v.y, v.z);
        dummy.scale.set(s, s, s);
        dummy.updateMatrix();
        growthInstancedMesh.setMatrixAt(i, dummy.matrix);

        if (v.d < 0.55) {
          color.copy(lowCol).lerp(midCol, clamp((v.d - 0.15) / 0.4, 0, 1));
        } else {
          color.copy(midCol).lerp(highCol, clamp((v.d - 0.55) / 0.45, 0, 1));
        }
        growthInstancedMesh.setColorAt(i, color);
      }
      growthInstancedMesh.count = n;
      growthInstancedMesh.instanceMatrix.needsUpdate = true;
      if (growthInstancedMesh.instanceColor) {
        growthInstancedMesh.instanceColor.needsUpdate = true;
      }
    }

    // Update metadata label (#lblGrowthMeta)
    const iter = frame.iteration ?? frame.iter ?? '-';
    const beta = frame.beta !== undefined && frame.beta !== null ? roundTo(Number(frame.beta), 2) : '-';
    const compliance = frame.compliance !== undefined && frame.compliance !== null
      ? Number(frame.compliance).toExponential(2)
      : '-';
    let vfStr = '-';
    if (frame.volfrac !== undefined && frame.volfrac !== null) {
      const vfNum = Number(frame.volfrac);
      vfStr = vfNum <= 1.05 ? `${roundTo(vfNum * 100, 1)}%` : `${roundTo(vfNum, 1)}%`;
    }

    const lblMeta = document.getElementById('lblGrowthMeta');
    if (lblMeta) {
      lblMeta.textContent = `iter ${iter} • β=${beta} • C=${compliance} • volfrac=${vfStr}`;
    }

    const lblPct = document.getElementById('lblGrowthPct');
    if (lblPct) {
      const dispPct = frame.progress_pct !== undefined ? Math.round(Number(frame.progress_pct)) : Math.round(growthPct);
      lblPct.textContent = `${dispPct}%`;
    }
  }

  function scrubGrowthFrame(pctOrVal) {
    const pct = clamp(Number(pctOrVal) || 0, 0, 100);
    growthPct = pct;

    const slider = document.getElementById('rngGrowthTimeline') || document.getElementById('growthTimelineSlider');
    if (slider && Number(slider.value) !== Math.round(pct)) {
      slider.value = String(Math.round(pct));
    }

    if (!growthFrames.length) return -1;

    let bestIdx = 0;
    if (growthFrames.every((f) => Number.isFinite(Number(f.progress_pct)))) {
      let bestDist = Infinity;
      for (let i = 0; i < growthFrames.length; i += 1) {
        const d = Math.abs(Number(growthFrames[i].progress_pct) - pct);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = i;
        }
      }
    } else {
      bestIdx = Math.round((pct / 100) * (growthFrames.length - 1));
    }

    renderGrowthFrameAt(bestIdx);
    return bestIdx;
  }

  function stopGrowthPlayback() {
    if (growthTimer) {
      clearInterval(growthTimer);
      growthTimer = null;
    }
    growthPlaying = false;
    updateGrowthUIButtons();
  }

  async function loadGrowthFrames() {
    const en = isEnglish();
    try {
      const res = await apiFetch('/api/morpho/growth_frames');
      if (!res.ok) {
        const msg = await res.text();
        throw new Error(msg || `HTTP ${res.status}`);
      }
      const data = await res.json();
      const rawFrames = Array.isArray(data?.frames)
        ? data.frames
        : (Array.isArray(data?.growth_frames) ? data.growth_frames : []);

      growthMeta = data || {};
      growthStateVersion = getCurrentState()?.state_version ?? null;
      growthFrames = rawFrames.map((fr) => ({
        ...fr,
        _parsedVoxels: extractFrameVoxels(fr, growthMeta),
      }));

      if (!growthFrames.length) {
        notify(
          en
            ? 'No morphogenesis growth frames available yet — run 3D FEM first.'
            : 'Brak klatek wzrostu morfogenezy — uruchom najpierw MES 3D.',
          'warn'
        );
        return [];
      }

      rebuildGrowthInstancedMesh();
      scrubGrowthFrame(growthPct);
      return growthFrames;
    } catch (err) {
      notify(
        `${en ? 'Failed to load growth frames' : 'Błąd ładowania klatek wzrostu'}: ${err?.message || err}`,
        'warn'
      );
      return [];
    }
  }

  async function toggleGrowthTimeline(forceState) {
    const next = typeof forceState === 'boolean' ? forceState : !growthVisible;
    growthVisible = next;

    if (!next) {
      stopGrowthPlayback();
      if (growthGroup) growthGroup.visible = false;
      setModelMeshesSuppressed(false);
      updateGrowthUIButtons();
      return false;
    }

    if (!growthFrames.length) {
      await loadGrowthFrames();
    }
    if (!growthFrames.length) {
      growthVisible = false;
      updateGrowthUIButtons();
      return false;
    }

    const group = ensureGrowthGroup();
    if (group) group.visible = true;
    setModelMeshesSuppressed(true);
    scrubGrowthFrame(growthPct);
    updateGrowthUIButtons();
    return true;
  }

  async function playPauseGrowth() {
    if (growthPlaying) {
      stopGrowthPlayback();
      return false;
    }

    if (!growthVisible) {
      const ok = await toggleGrowthTimeline(true);
      if (!ok) return false;
    } else if (!growthFrames.length) {
      await loadGrowthFrames();
    }

    if (!growthFrames.length) return false;

    if (growthPct >= 99) {
      growthPct = 0;
      scrubGrowthFrame(0);
    }

    growthPlaying = true;
    updateGrowthUIButtons();

    growthTimer = setInterval(() => {
      if (!growthVisible || !growthFrames.length) {
        stopGrowthPlayback();
        return;
      }
      growthPct = growthPct >= 100 ? 0 : Math.min(100, growthPct + 2.5);
      scrubGrowthFrame(growthPct);
    }, 110);

    return true;
  }

  // =========================================================================
  // 3. DIRECT 3D PHYSICS GIZMOS (pure THREE.Raycaster + THREE.Plane)
  // =========================================================================
  let gizmosGroup = null;
  let gizmosEnabled = false;
  let gizmoPickTargets = [];
  let listenersAttached = false;
  let activeDomElement = null;

  const raycaster = new THREE.Raycaster();
  const pointerNdc = new THREE.Vector2();
  const dragPlane = new THREE.Plane();
  const planeHit = new THREE.Vector3();
  const dragOffset = new THREE.Vector3();
  const camDir = new THREE.Vector3();

  let dragState = null; // { kind, zoneIndex, handleMesh, draftSpec, prevControlsEnabled, shaftMesh, zoneHandleMesh, forceScaleNPerMm }

  function ensureGizmosGroup() {
    const scene = getScene();
    if (!scene) return null;
    if (!gizmosGroup) {
      gizmosGroup = new THREE.Group();
      gizmosGroup.name = 'morphoPhysicsGizmosGroup';
      gizmosGroup.visible = false;
      scene.add(gizmosGroup);
    } else if (gizmosGroup.parent !== scene) {
      scene.add(gizmosGroup);
    }
    return gizmosGroup;
  }

  function updateGizmosButtonUI() {
    const btn = document.getElementById('btnToggleGizmos3D') || document.getElementById('btnGizmos3D');
    if (btn) btn.classList.toggle('btn-active', gizmosEnabled);
  }

  function getPointerNdc(ev) {
    const renderer = getRenderer();
    const dom = renderer?.domElement;
    if (!dom) return false;
    const rect = dom.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    return true;
  }

  function syncForceDomInputs(forceN, dirVec) {
    const rngForce = document.getElementById('rngForce');
    const valForce = document.getElementById('valForce');
    if (rngForce) rngForce.value = String(Math.round(forceN));
    if (valForce) valForce.innerText = `${Math.round(forceN)} N`;

    const pldSel = document.getElementById('primaryLoadDirSelect');
    const pldWrap = document.getElementById('primaryLoadCustomWrap');
    if (pldSel && pldSel.value !== 'custom') {
      pldSel.value = 'custom';
    }
    if (pldWrap) {
      pldWrap.style.display = 'flex';
    }

    const inX = document.getElementById('loadDirX');
    const inY = document.getElementById('loadDirY');
    const inZ = document.getElementById('loadDirZ');
    if (inX) inX.value = String(roundTo(dirVec.x, 3));
    if (inY) inY.value = String(roundTo(dirVec.y, 3));
    if (inZ) inZ.value = String(roundTo(dirVec.z, 3));
  }

  function updateLoadShaftGeometry(shaftMesh, origin, tip) {
    if (!shaftMesh) return;
    const delta = tip.clone().sub(origin);
    const len = Math.max(0.5, delta.length());
    shaftMesh.position.copy(origin).addScaledVector(delta, 0.5);
    shaftMesh.scale.set(1, len, 1);
    orientYUpToDir(shaftMesh, delta.normalize());
  }

  function handlePointerDown(ev) {
    if (!gizmosEnabled || !gizmosGroup || !gizmosGroup.visible) return;
    if (ev.button !== undefined && ev.button !== 0) return;

    const camera = getCamera();
    const controls = getControls();
    const renderer = getRenderer();
    if (!camera || !renderer || !gizmoPickTargets.length) return;
    if (!getPointerNdc(ev)) return;

    raycaster.setFromCamera(pointerNdc, camera);
    const hits = raycaster.intersectObjects(gizmoPickTargets, false);
    if (!hits.length) return;

    const hitObj = hits[0].object;
    const meta = hitObj.userData || {};
    if (meta.gizmoKind !== 'zone_center' && meta.gizmoKind !== 'load_tip') return;

    const state = getCurrentState();
    const baseSpec = typeof ctx.buildSpecFromControls === 'function' && state?.spec
      ? ctx.buildSpecFromControls(true)
      : structuredClone(state?.spec || {});

    if (!Array.isArray(baseSpec.zones) || !baseSpec.zones[meta.zoneIndex]) return;

    ev.stopPropagation();
    if (ev.preventDefault) ev.preventDefault();

    const prevControlsEnabled = controls ? controls.enabled : true;
    if (controls) controls.enabled = false;

    const handlePos = hitObj.position.clone();
    camera.getWorldDirection(camDir).negate();
    dragPlane.setFromNormalAndCoplanarPoint(camDir, handlePos);

    if (raycaster.ray.intersectPlane(dragPlane, planeHit)) {
      dragOffset.copy(handlePos).sub(planeHit);
    } else {
      dragOffset.set(0, 0, 0);
    }

    hitObj.scale.setScalar(1.28);
    if (renderer.domElement) {
      renderer.domElement.style.cursor = 'grabbing';
      try {
        renderer.domElement.setPointerCapture?.(ev.pointerId);
      } catch (_e) {}
    }

    dragState = {
      kind: meta.gizmoKind,
      zoneIndex: meta.zoneIndex,
      handleMesh: hitObj,
      linkedLoadTip: meta.linkedLoadTip || null,
      linkedShaft: meta.linkedShaft || null,
      zoneHandleMesh: meta.zoneHandleMesh || null,
      forceScaleNPerMm: meta.forceScaleNPerMm || 15,
      draftSpec: baseSpec,
      prevControlsEnabled,
      pointerId: ev.pointerId,
      startPos: handlePos.clone(),
    };
  }

  function _updateGizmoDeltaHud(dx, dy, dz, axisLock, snapMm, show) {
    if (typeof document === 'undefined') return;
    let el = document.getElementById('gizmoDeltaHud');
    if (!show) {
      if (el) el.style.display = 'none';
      return;
    }
    if (!el) {
      el = document.createElement('div');
      el.id = 'gizmoDeltaHud';
      el.style.cssText = 'position:fixed;bottom:14px;left:50%;transform:translateX(-50%);z-index:9000;background:rgba(15,23,42,0.88);border:1px solid #38bdf8;color:#e0f2fe;padding:4px 10px;border-radius:999px;font:600 11px monospace;pointer-events:none;';
      document.body.appendChild(el);
    }
    const lockTxt = axisLock ? ` [oś ${axisLock.toUpperCase()}]` : '';
    const snapTxt = snapMm > 0 ? ` [snap ${snapMm}mm]` : '';
    el.textContent = `Δx ${dx >= 0 ? '+' : ''}${dx.toFixed(1)}  Δy ${dy >= 0 ? '+' : ''}${dy.toFixed(1)}  Δz ${dz >= 0 ? '+' : ''}${dz.toFixed(1)} mm${lockTxt}${snapTxt}`;
    el.style.display = 'block';
  }

  function handlePointerMove(ev) {
    if (!gizmosEnabled || !gizmosGroup || !gizmosGroup.visible) return;
    const camera = getCamera();
    const renderer = getRenderer();
    if (!camera || !renderer) return;
    if (!getPointerNdc(ev)) return;

    raycaster.setFromCamera(pointerNdc, camera);

    if (!dragState) {
      const hits = raycaster.intersectObjects(gizmoPickTargets, false);
      if (renderer.domElement) {
        renderer.domElement.style.cursor = hits.length > 0 ? 'grab' : '';
      }
      return;
    }

    ev.stopPropagation();
    if (!raycaster.ray.intersectPlane(dragPlane, planeHit)) return;

    const newPos = planeHit.clone().add(dragOffset);
    // Axis lock (window._gizmoAxisLock = 'x'|'y'|'z') & snap (Shift=5mm, Alt=1mm, or window._gizmoSnapMm)
    const axisLock = (typeof window !== 'undefined' && window._gizmoAxisLock) || null;
    if (axisLock === 'x' && dragState.startPos) { newPos.y = dragState.startPos.y; newPos.z = dragState.startPos.z; }
    if (axisLock === 'y' && dragState.startPos) { newPos.x = dragState.startPos.x; newPos.z = dragState.startPos.z; }
    if (axisLock === 'z' && dragState.startPos) { newPos.x = dragState.startPos.x; newPos.y = dragState.startPos.y; }
    const snapMm = ev.shiftKey ? 5 : (ev.altKey ? 1 : Number((typeof window !== 'undefined' && window._gizmoSnapMm) || 0));
    if (snapMm > 0) {
      newPos.x = Math.round(newPos.x / snapMm) * snapMm;
      newPos.y = Math.round(newPos.y / snapMm) * snapMm;
      newPos.z = Math.round(newPos.z / snapMm) * snapMm;
    }
    const maxBound = getDomainMaxDim() * 1.5;
    newPos.x = clamp(newPos.x, -maxBound, maxBound);
    newPos.y = clamp(newPos.y, -maxBound, maxBound);
    newPos.z = clamp(newPos.z, -maxBound, maxBound);
    if (dragState.startPos) {
      _updateGizmoDeltaHud(newPos.x - dragState.startPos.x, newPos.y - dragState.startPos.y, newPos.z - dragState.startPos.z, axisLock, snapMm, true);
    }

    const zone = dragState.draftSpec.zones[dragState.zoneIndex];
    if (!zone) return;

    if (dragState.kind === 'zone_center') {
      const prevPos = dragState.handleMesh.position.clone();
      const moveDelta = newPos.clone().sub(prevPos);
      dragState.handleMesh.position.copy(newPos);
      zone.center = [roundTo(newPos.x, 2), roundTo(newPos.y, 2), roundTo(newPos.z, 2)];

      if (dragState.linkedLoadTip) {
        dragState.linkedLoadTip.position.add(moveDelta);
        updateLoadShaftGeometry(dragState.linkedShaft, newPos, dragState.linkedLoadTip.position);
      }
    } else if (dragState.kind === 'load_tip') {
      const origin = dragState.zoneHandleMesh
        ? dragState.zoneHandleMesh.position.clone()
        : new THREE.Vector3(zone.center[0], zone.center[1], zone.center[2]);

      const delta = newPos.clone().sub(origin);
      if (delta.lengthSq() < 1e-6) {
        delta.set(0, 0, -2.0);
        newPos.copy(origin).add(delta);
      } else if (delta.length() < 2.0) {
        delta.normalize().multiplyScalar(2.0);
        newPos.copy(origin).add(delta);
      }

      dragState.handleMesh.position.copy(newPos);
      orientYUpToDir(dragState.handleMesh, delta.clone().normalize());
      updateLoadShaftGeometry(dragState.linkedShaft, origin, newPos);

      const dir = delta.clone().normalize();
      const rawForce = clamp(delta.length() * dragState.forceScaleNPerMm, 0, 5000);
      const forceN = Math.round(rawForce / 5) * 5;

      zone.force_vector = [
        roundTo(dir.x * forceN, 1),
        roundTo(dir.y * forceN, 1),
        roundTo(dir.z * forceN, 1),
      ];
      dragState.draftSpec.loads = dragState.draftSpec.loads || {};
      dragState.draftSpec.loads.primary_load_mode = 'custom';
      dragState.draftSpec.loads.primary_load_dir = [
        roundTo(dir.x, 3),
        roundTo(dir.y, 3),
        roundTo(dir.z, 3),
      ];

      syncForceDomInputs(forceN, dir);
    }
  }

  function handlePointerUp(ev) {
    if (!dragState) return;
    const finished = dragState;
    dragState = null;

    if (finished.handleMesh) {
      finished.handleMesh.scale.setScalar(1.0);
    }
    _updateGizmoDeltaHud(0, 0, 0, null, 0, false);

    const controls = getControls();
    if (controls) controls.enabled = finished.prevControlsEnabled;

    const renderer = getRenderer();
    if (renderer?.domElement) {
      renderer.domElement.style.cursor = '';
      try {
        if (finished.pointerId !== undefined) {
          renderer.domElement.releasePointerCapture?.(finished.pointerId);
        }
      } catch (_e) {}
    }

    const curState = getCurrentState();
    if (curState && finished.draftSpec) {
      curState.spec = finished.draftSpec;
    }

    if (typeof ctx.onZonesMutated === 'function') {
      ctx.onZonesMutated(finished.draftSpec);
    } else if (typeof window !== 'undefined' && typeof window.scheduleRebuild === 'function') {
      window.scheduleRebuild(false);
    }
  }

  function ensureGizmoListenersAttached() {
    const dom = getRenderer()?.domElement;
    if (!dom) return;
    if (listenersAttached && activeDomElement === dom) return;
    detachGizmoListeners();

    dom.addEventListener('pointerdown', handlePointerDown, { capture: true });
    window.addEventListener('pointermove', handlePointerMove, { capture: true });
    window.addEventListener('pointerup', handlePointerUp, { capture: true });
    window.addEventListener('pointercancel', handlePointerUp, { capture: true });
    listenersAttached = true;
    activeDomElement = dom;
  }

  function detachGizmoListeners() {
    if (!listenersAttached) return;
    if (activeDomElement) {
      activeDomElement.removeEventListener('pointerdown', handlePointerDown, { capture: true });
      activeDomElement.style.cursor = '';
    }
    window.removeEventListener('pointermove', handlePointerMove, { capture: true });
    window.removeEventListener('pointerup', handlePointerUp, { capture: true });
    window.removeEventListener('pointercancel', handlePointerUp, { capture: true });
    listenersAttached = false;
    activeDomElement = null;
  }

  function rebuildGizmos3D() {
    const group = ensureGizmosGroup();
    if (!group) return 0;
    ensureGizmoListenersAttached();
    disposeGroupChildren(group);
    gizmoPickTargets = [];

    const spec = getCurrentState()?.spec;
    const zones = Array.isArray(spec?.zones) ? spec.zones : [];
    if (!zones.length) {
      group.visible = false;
      return 0;
    }

    const maxDim = getDomainMaxDim();
    const handleR = clamp(maxDim * 0.028, 2.2, 6.8);
    const sphereGeo = new THREE.SphereGeometry(handleR, 16, 12);
    const haloGeo = new THREE.TorusGeometry(handleR * 1.45, handleR * 0.16, 8, 24);
    const shaftGeo = new THREE.CylinderGeometry(handleR * 0.24, handleR * 0.24, 1.0, 10);
    const tipGeo = new THREE.ConeGeometry(handleR * 0.95, handleR * 2.4, 12);

    const baseLoadLen = clamp(maxDim * 0.24, 18, 56);

    for (let i = 0; i < zones.length; i += 1) {
      const z = zones[i];
      if (!z || !Array.isArray(z.center) || z.center.length < 3) continue;

      const color = ROLE_COLORS[z.role] ?? 0x38bdf8;
      const mat = new THREE.MeshBasicMaterial({
        color,
        transparent: true,
        opacity: 0.92,
        depthTest: false,
        toneMapped: false,
      });

      const handleMesh = new THREE.Mesh(sphereGeo.clone(), mat);
      handleMesh.position.set(Number(z.center[0]) || 0, Number(z.center[1]) || 0, Number(z.center[2]) || 0);
      handleMesh.renderOrder = 20;

      const haloMat = new THREE.MeshBasicMaterial({
        color: 0xffffff,
        transparent: true,
        opacity: 0.55,
        depthTest: false,
      });
      const haloMesh = new THREE.Mesh(haloGeo.clone(), haloMat);
      handleMesh.add(haloMesh);

      handleMesh.userData = {
        gizmoKind: 'zone_center',
        zoneIndex: i,
        zoneName: z.name || `zone_${i}`,
        role: z.role || 'anchor',
      };

      group.add(handleMesh);
      gizmoPickTargets.push(handleMesh);

      if (z.role === 'load') {
        const customDir = spec?.loads?.primary_load_mode === 'custom' && Array.isArray(spec?.loads?.primary_load_dir)
          ? spec.loads.primary_load_dir
          : null;
        const fv = Array.isArray(z.force_vector) && z.force_vector.length >= 3 ? z.force_vector : [0, 0, -250];
        const rawMag = Math.hypot(Number(fv[0]) || 0, Number(fv[1]) || 0, Number(fv[2]) || 0);
        const dirArr = customDir || (rawMag > 1e-3 ? fv : [0, 0, -1]);
        const dir = new THREE.Vector3(Number(dirArr[0]) || 0, Number(dirArr[1]) || 0, Number(dirArr[2]) || -1);
        if (dir.lengthSq() < 1e-6) dir.set(0, 0, -1);
        dir.normalize();

        const forceN = rawMag > 1e-3 ? rawForceOrSlider(rawMag) : 250;
        const arrowLen = clamp(baseLoadLen * (0.65 + clamp(forceN / 1000, 0, 1.5)), 14, maxDim * 0.6);
        const forceScaleNPerMm = Math.max(5, forceN / Math.max(1, arrowLen));

        const tipPos = handleMesh.position.clone().addScaledVector(dir, arrowLen);

        const shaftMat = new THREE.MeshBasicMaterial({
          color: 0xfbbf24,
          transparent: true,
          opacity: 0.88,
          depthTest: false,
          toneMapped: false,
        });
        const shaftMesh = new THREE.Mesh(shaftGeo.clone(), shaftMat);
        shaftMesh.renderOrder = 19;
        updateLoadShaftGeometry(shaftMesh, handleMesh.position, tipPos);
        group.add(shaftMesh);

        const tipMat = new THREE.MeshBasicMaterial({
          color: 0xf59e0b,
          transparent: true,
          opacity: 0.98,
          depthTest: false,
          toneMapped: false,
        });
        const tipMesh = new THREE.Mesh(tipGeo.clone(), tipMat);
        tipMesh.position.copy(tipPos);
        tipMesh.renderOrder = 21;
        orientYUpToDir(tipMesh, dir);
        tipMesh.userData = {
          gizmoKind: 'load_tip',
          zoneIndex: i,
          zoneName: z.name || `load_${i}`,
          zoneHandleMesh: handleMesh,
          linkedShaft: shaftMesh,
          forceScaleNPerMm,
        };

        handleMesh.userData.linkedLoadTip = tipMesh;
        handleMesh.userData.linkedShaft = shaftMesh;

        group.add(tipMesh);
        gizmoPickTargets.push(tipMesh);
      }
    }

    sphereGeo.dispose();
    haloGeo.dispose();
    shaftGeo.dispose();
    tipGeo.dispose();

    group.visible = gizmosEnabled && gizmoPickTargets.length > 0;
    return gizmoPickTargets.length;
  }

  function rawForceOrSlider(zoneMag) {
    const slVal = parseFloat(document.getElementById('rngForce')?.value || '');
    if (Number.isFinite(slVal) && slVal > 0 && zoneMag <= 0) return slVal;
    return zoneMag;
  }

  function toggleGizmos3D(forceState) {
    const next = typeof forceState === 'boolean' ? forceState : !gizmosEnabled;
    gizmosEnabled = next;
    updateGizmosButtonUI();

    if (next) {
      rebuildGizmos3D();
      if (gizmosGroup) gizmosGroup.visible = gizmoPickTargets.length > 0;
      if (!gizmoPickTargets.length) {
        notify(
          isEnglish()
            ? 'No functional zones to drag — load a model or preset first.'
            : 'Brak stref funkcjonalnych do przesuwania — wczytaj najpierw model lub preset.',
          'warn'
        );
      }
    } else if (gizmosGroup) {
      gizmosGroup.visible = false;
    }
    return gizmosEnabled;
  }

  // =========================================================================
  // 4. TURNTABLE & SPECIMEN SHOWCASE
  // =========================================================================
  let showcaseActive = false;

  function toggleShowcaseSpecimen(forceState) {
    const controls = getControls();
    const next = typeof forceState === 'boolean' ? forceState : !showcaseActive;
    showcaseActive = next;

    if (controls) {
      controls.autoRotate = showcaseActive;
      controls.autoRotateSpeed = 1.6;
      controls.enableDamping = true;
    }

    const btn = document.getElementById('btnShowcaseSpecimen');
    if (btn) btn.classList.toggle('btn-active', showcaseActive);

    return showcaseActive;
  }

  function openSpecimenReport() {
    const win = window.open('/api/specimen_report', '_blank', 'noopener');
    if (!win) {
      notify(
        isEnglish()
          ? 'Popup blocked — allow popups to open the specimen report.'
          : 'Okno zablokowane — zezwól na wyskakujące okna, aby otworzyć raport okazu.',
        'warn'
      );
    }
    return Boolean(win);
  }

  // =========================================================================
  // 5. 2-VARIANT BREEDING
  // =========================================================================
  function getSelectedBreedCheckboxes() {
    const grid = document.getElementById('variantsGalleryGrid');
    if (!grid) return [];
    return Array.from(grid.querySelectorAll('.chk-breed-variant:checked'));
  }

  function onBreedSelectionChange() {
    const checked = getSelectedBreedCheckboxes();
    const count = checked.length;
    const btn = document.getElementById('btnBreedSelected') || document.getElementById('btnBreedVariants') || document.getElementById('btnBreedSelectedVariants');
    if (btn) {
      btn.disabled = count !== 2;
      btn.dataset.selectedCount = String(count);
    }
    const badge = document.getElementById('lblBreedCount') || document.getElementById('breedSelectionCount');
    if (badge) {
      badge.textContent = `${count}/2`;
    }
    return count;
  }

  async function breedSelectedVariants() {
    const en = isEnglish();
    const checked = getSelectedBreedCheckboxes();
    if (checked.length !== 2) {
      notify(
        en
          ? `Select exactly 2 variants to breed (selected: ${checked.length}).`
          : `Wybierz dokładnie 2 warianty do krzyżowania (zaznaczono: ${checked.length}).`,
        'warn'
      );
      return null;
    }

    const grid = document.getElementById('variantsGalleryGrid');
    const variantA = checked[0].dataset.variantId || checked[0].value;
    const variantB = checked[1].dataset.variantId || checked[1].value;
    const batchId =
      checked[0].dataset.batchId ||
      grid?.dataset?.batchId ||
      getCurrentState()?.latest_variants?.batch_id ||
      null;

    const weightRaw = parseFloat(document.getElementById('rngBreedWeight')?.value ?? '0.5');
    const weightA = Number.isFinite(weightRaw) ? clamp(weightRaw, 0.1, 0.9) : 0.5;

    const statusEl = document.getElementById('variantsModalStatus');
    const btn = document.getElementById('btnBreedSelected') || document.getElementById('btnBreedVariants') || document.getElementById('btnBreedSelectedVariants');
    if (btn) btn.disabled = true;
    if (statusEl) {
      statusEl.style.color = 'var(--muted)';
      statusEl.innerText = en
        ? `🧬 Breeding ${variantA} × ${variantB} (stress-weighted 3D crossover)...`
        : `🧬 Krzyżowanie ${variantA} × ${variantB} (krzyżowanie 3D ważone naprężeniami)...`;
    }

    try {
      const data = await postJson(
        '/api/variants/breed',
        {
          batch_id: batchId,
          variant_id_a: variantA,
          variant_id_b: variantB,
          weight_a: weightA,
        },
        en ? 'Variant breeding failed' : 'Błąd krzyżowania wariantów'
      );

      if (typeof ctx.refreshVariants === 'function') {
        await ctx.refreshVariants(data);
      }

      notify(
        en
          ? `🧬 Bred 3 offspring from ${variantA} × ${variantB}!`
          : `🧬 Wyhodowano 3 potomków z ${variantA} × ${variantB}!`,
        'ok'
      );
      return data;
    } catch (err) {
      if (statusEl) {
        statusEl.style.color = 'var(--err-text)';
        statusEl.innerText = `❌ ${escapeHtml(err?.message || err)}`;
      }
      return null;
    } finally {
      onBreedSelectionChange();
    }
  }

  // =========================================================================
  // 6. REALITY BRIDGE CALIBRATION
  // =========================================================================
  async function downloadCalibrationCoupons() {
    const en = isEnglish();
    setLoading(
      true,
      en ? 'Generating calibration coupons STL...' : 'Generowanie kuponów kalibracyjnych STL...'
    );
    try {
      const res = await apiFetch('/api/download/calibration_coupons_stl');
      if (!res.ok) {
        const err = await res.text();
        throw new Error(err || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'biotop_calibration_coupons.stl';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      notify(
        en
          ? '📐 Downloaded 3-in-1 calibration coupons STL!'
          : '📐 Pobrano płytkę kuponów kalibracyjnych 3-w-1 STL!',
        'ok'
      );
      return true;
    } catch (err) {
      notify(
        `${en ? 'Coupon download error' : 'Błąd pobierania kuponów'}: ${err?.message || err}`,
        'warn'
      );
      return false;
    } finally {
      setLoading(false);
    }
  }

  async function submitRealityCalibration(measurementsOverride = null) {
    const hasOverride = Boolean(
      measurementsOverride &&
      typeof measurementsOverride === 'object' &&
      !(typeof Event !== 'undefined' && measurementsOverride instanceof Event)
    );
    const overrideObj = hasOverride ? measurementsOverride : null;
    const en = isEnglish();
    const state = getCurrentState();
    const profileId =
      overrideObj?.profile_id ||
      document.getElementById('bedPresetSelect')?.value ||
      state?.spec?.bionic?.printer_profile ||
      'creality_k1';

    if (profileId === 'custom') {
      notify(
        en
          ? 'Save your custom printer profile first before storing Reality Bridge calibration.'
          : 'Zapisz najpierw własny profil drukarki, aby przypisać kalibrację Reality Bridge.',
        'warn'
      );
      return null;
    }

    const readNum = (id, fallback) => {
      const el = document.getElementById(id);
      if (!el) return fallback;
      const v = parseFloat(el.value);
      return Number.isFinite(v) ? v : fallback;
    };

    const defaultNomWall = readNum(
      'inpPrintWallMm',
      state?.spec?.bionic?.cortical_shell_mm || ((state?.spec?.bionic?.nozzle_mm || 0.4) * 3)
    );

    const payload = overrideObj
      ? { ...overrideObj }
      : {
          measured_wall_mm: readNum('inpCalMeasuredWallMm', defaultNomWall),
          nominal_wall_mm: readNum('inpCalNominalWallMm', defaultNomWall),
          measured_span_mm: readNum('inpCalMeasuredSpanMm', 60.0),
          nominal_span_mm: readNum('inpCalNominalSpanMm', 60.0),
          ...(Number.isFinite(readNum('inpCalSeamFitMm', NaN)) ? { best_seam_clearance_mm: readNum('inpCalSeamFitMm', NaN) } : {}),      // left empty: not measured
          max_clean_overhang_deg: readNum('inpCalOverhangMaxDeg', 50),
          measured_strength_factor: readNum('inpCalStrengthFactor', 1.0),
        };

    setLoading(
      true,
      en ? `Calibrating profile ${profileId}...` : `Kalibracja profilu ${profileId}...`
    );
    try {
      const data = await postJson(
        `/api/printer_profiles/${encodeURIComponent(profileId)}/calibrate`,
        payload,
        en ? 'Calibration failed' : 'Błąd kalibracji profilu'
      );

      if (state && data?.printer_presets) {
        state.printer_presets = data.printer_presets;
      }

      const cal = data?.calibration || data?.reality_calibration || data || {};
      const wallOff = cal.calibrated_wall_offset_mm ?? 0;
      const seamClr = cal.calibrated_seam_clearance_mm ?? payload.best_seam_clearance_mm;
      const seamEn = seamClr == null ? 'gap not measured' : `seam ${seamClr} mm`, seamPl = seamClr == null ? 'luzu nie mierzono' : `luz ${seamClr} mm`;
      const shrinkPct = cal.xy_shrinkage_comp_pct ?? 0;

      const lbl = document.getElementById('lblRealityCalStatus') || document.getElementById('realityCalSummary');
      if (lbl) {
        lbl.textContent = en
          ? `Wall offset: ${wallOff} mm • ${seamEn} • XY comp: ${shrinkPct}%`
          : `Korekta ścianki: ${wallOff} mm • ${seamPl} • Skurcz XY: ${shrinkPct}%`;
      }

      if (data?.spec && typeof ctx.applyStateToUI === 'function') {
        ctx.applyStateToUI(data, false);
      }

      notify(
        en
          ? `✅ Reality Bridge calibrated (${profileId}): wall ${wallOff} mm, ${seamEn}`
          : `✅ Skalibrowano Reality Bridge (${profileId}): ścianka ${wallOff} mm, ${seamPl}`,
        'ok'
      );
      return data;
    } catch (_err) {
      return null;
    } finally {
      setLoading(false);
    }
  }

  // =========================================================================
  // LIFECYCLE SYNC & CLEANUP
  // =========================================================================
  function syncFromState(data) {
    if (gizmosEnabled) {
      rebuildGizmos3D();
    }
    if (data?.state_version !== undefined && data.state_version !== growthStateVersion) {
      growthFrames = [];
      if (growthVisible) {
        loadGrowthFrames();
      }
    }
    if (wolffVisible && data?.state_version !== undefined && data.state_version !== wolffStateVersion) {
      refreshWolffLines();
    }
  }

  function dispose() {
    stopGrowthPlayback();
    detachGizmoListeners();
    clearWolffLines();
    if (growthGroup) {
      disposeGroupChildren(growthGroup);
      growthGroup.visible = false;
    }
    if (gizmosGroup) {
      disposeGroupChildren(gizmosGroup);
      gizmosGroup.visible = false;
    }
    setModelMeshesSuppressed(false);
    toggleShowcaseSpecimen(false);
  }

  return {
    toggleWolffLines,
    refreshWolffLines,
    clearWolffLines,
    toggleGrowthTimeline,
    scrubGrowthFrame,
    playPauseGrowth,
    loadGrowthFrames,
    toggleGizmos3D,
    rebuildGizmos3D,
    toggleShowcaseSpecimen,
    openSpecimenReport,
    breedSelectedVariants,
    onBreedSelectionChange,
    downloadCalibrationCoupons,
    submitRealityCalibration,
    syncFromState,
    tick,
    dispose,
    isWolffVisible: () => wolffVisible,
    isGrowthVisible: () => growthVisible,
    isGizmosEnabled: () => gizmosEnabled,
    isShowcaseActive: () => showcaseActive,
  };
}
