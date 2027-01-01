"""Bodies of the first screen of the Atlas (`static/atlas/data/*.bin`) from the examples of the program.

    python scripts/atlas_gallery.py hall=hall_leaf_veins --look 0.75 0.3 [--stl body.stl]

Builds the example the way a click on it does, makes a light copy (Blender's quadric simplification when it is installed, otherwise the
program's own), and compares it with the full body: the first screen has to show the very body that a click opens.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "biotopo" / "web" / "static" / "atlas" / "data"
MOST = 490_000                                                       # bytes of one file: the first screen has to open as fast as before
BLENDER = """
import bpy, sys
src, out, faces = sys.argv[-3], sys.argv[-2], int(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.stl_import(filepath=src) if hasattr(bpy.ops.wm, "stl_import") else bpy.ops.import_mesh.stl(filepath=src)
o = bpy.context.selected_objects[0]
bpy.context.view_layer.objects.active = o
m = o.modifiers.new("light", "DECIMATE")
m.ratio = min(1.0, faces / len(o.data.polygons))
m.use_collapse_triangulate = True
bpy.ops.object.modifier_apply(modifier="light")
bpy.ops.wm.stl_export(filepath=out) if hasattr(bpy.ops.wm, "stl_export") else bpy.ops.export_mesh.stl(filepath=out)
"""


def built(preset: str):
    """The body a click on the example gives."""
    os.environ.setdefault("BIOTOPO_WORKSPACE_DIR", tempfile.mkdtemp(prefix="atlas-gallery-"))
    from biotopo.models import PRESETS
    from biotopo.web import app

    spec = PRESETS[preset].model_copy(deep=True)
    spec.optimizer.final_check = "off"
    app._run_to_stage(spec, 4)
    return app.STATE["latest_mesh"]


def light(mesh, faces: int):
    import trimesh

    if len(mesh.faces) <= faces:
        return mesh
    if shutil.which("blender"):
        with tempfile.TemporaryDirectory() as d:
            src, out, code = Path(d, "in.stl"), Path(d, "out.stl"), Path(d, "light.py")
            mesh.export(src)
            code.write_text(BLENDER, encoding="utf-8")
            subprocess.run(["blender", "-b", "--factory-startup", "-P", str(code), "--", str(src), str(out), str(faces)], check=True, capture_output=True)
            return trimesh.load(out, force="mesh")
    from biotopo.engine.preview_renderer import _decimate_vertex_cluster

    size = float(np.ptp(mesh.bounds, axis=0).max())
    for cells in range(200, 40, -10):
        v, f, _ = _decimate_vertex_cluster(np.asarray(mesh.vertices), np.asarray(mesh.faces), None, size / cells)
        if len(f) <= faces:
            return trimesh.Trimesh(v, f, process=False)
    raise SystemExit("The body does not get light enough.")


def pack_body(mesh, preset: str, look, scale: float, turn: float = 0.0) -> bytes:
    from biotopo.models import PRESETS
    from biotopo.web.atlas import _grid, _phase, glass_blocks, pack

    v, f = np.asarray(mesh.vertices, float), np.asarray(mesh.faces)
    lo, size = v.min(0), float(np.ptp(v, axis=0).max())
    blocks = [("position", _grid(v, lo, size)), ("index", f.astype(np.uint16 if len(v) < 65536 else np.uint32).reshape(-1))]
    phase = _phase(v, PRESETS[preset])
    if phase is not None:
        blocks.append(("growth", (np.clip(phase, 0, 1) * 255).astype(np.uint8)))
    blocks += glass_blocks(PRESETS[preset], v, lo, size)
    return pack({"lo": np.round(lo, 3).tolist(), "size": size, "look": list(look), "gallery": scale, "turn": turn}, blocks)


def with_glass(name: str, preset: str) -> int:
    """Puts the panes of the windows into a file that is already there; the body in it stays the same to the byte. Gives the number of points."""
    import json

    from biotopo.models import PRESETS
    from biotopo.web.atlas import glass_blocks, pack

    path = DATA / f"{name}.bin"
    raw = path.read_bytes()
    n = int.from_bytes(raw[:4], "little")
    head = json.loads(raw[4:4 + n])
    blocks = [(k, np.frombuffer(raw, t, c, 4 + n + at)) for k, (t, at, c) in head.pop("blocks").items() if not k.startswith("glass_")]
    lo, size = np.array(head["lo"]), head["size"]
    v = (dict(blocks)["position"].reshape(-1, 3).astype(float) + 32767) / 65534 * size + lo
    glass = glass_blocks(PRESETS[preset], v, lo, size)
    path.write_bytes(pack(head, [*blocks, *glass]))
    return len(glass[0][1]) if glass else 0


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", help="name of the file=example of the program")
    p.add_argument("--look", type=float, nargs=2, default=(0.6, 0.27), help="angle round and up of the first view, radians")
    p.add_argument("--scale", type=float, default=1.0, help="size beside the others")
    p.add_argument("--turn", type=float, default=0.0, help="turned on the first screen, radians")
    p.add_argument("--faces", type=int, default=39_000)
    p.add_argument("--stl", help="the body, when it was built a moment ago")
    p.add_argument("--glass", action="store_true", help="only put panes into the windows of the present file")
    a = p.parse_args()
    sys.path.insert(0, str(ROOT))
    if a.glass:
        print(f"{a.what}: {with_glass(*a.what.split('='))} points of glass")
        return
    import trimesh
    from scipy.spatial import cKDTree

    name, preset = a.what.split("=")
    full = trimesh.load(a.stl, force="mesh") if a.stl else built(preset)
    small = light(full, a.faces)
    data = pack_body(small, preset, a.look, a.scale, a.turn)
    if len(data) > MOST:
        raise SystemExit(f"{len(data)} bytes, at most {MOST}: fewer --faces.")
    size = float(np.ptp(full.bounds, axis=0).max())
    off = cKDTree(full.vertices).query(small.vertices)[0].max() / size
    (DATA / f"{name}.bin").write_bytes(data)
    print(f"{name}: {len(full.faces)} -> {len(small.faces)} triangles, {len(data) // 1024} kB, farthest vertex {100 * off:.2f}% of the size, {np.round(full.extents).astype(int).tolist()} mm")


if __name__ == "__main__":
    main()
