"""Blender 4.2 LTS Bridge: Studio Scene Generation, Organic Remeshing & Custom Viewport Addon."""

from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from biotopo.models import BionicSpec

BLENDER_ADDON_CODE = '''# -*- coding: utf-8 -*-
bl_info = {
    "name": "BioTopo AI - Bionic & Topological Studio",
    "author": "BioTopo Studio",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar (N) > BioTopo AI",
    "description": "Generowanie struktur bionicznych (kość trabekularna, Gyroid, prawo Wolffa) i łącznik z BioTopo Web UI",
    "category": "3D View",
}

import json
import os
import urllib.request
import webbrowser
import bpy

def _get_api_base():
    return (os.environ.get("BIOTOPO_SERVER_URL", "http://127.0.0.1:8080") or "http://127.0.0.1:8080").strip().rstrip("/")

def _get_api_headers():
    key = os.environ.get("BIOTOPO_API_KEY", "").strip()
    return {"X-API-Key": key} if key else {}

API_BASE = _get_api_base()


class BIOTOPO_OT_sync_latest(bpy.types.Operator):
    bl_idname = "biotopo.sync_latest"
    bl_label = "Pobierz Najnowszy Model z BioTopo"
    bl_description = "Importuje ostatnio wygenerowaną siatkę bioniczną z serwera BioTopo Studio"

    def execute(self, context):
        try:
            api_base = _get_api_base()
            req_obj = urllib.request.Request(f"{api_base}/api/state", headers=_get_api_headers())
            req = urllib.request.urlopen(req_obj, timeout=5.0)
            data = json.loads(req.read().decode("utf-8"))
            stl_path = data.get("solver_meta", {}).get("stl_path")
            if not stl_path:
                self.report({'WARNING'}, "Brak wygenerowanego pliku STL w BioTopo Studio")
                return {'CANCELLED'}

            # Remove old bionic mesh if present
            old = bpy.data.objects.get("Bionic_Bone_Organ")
            if old:
                bpy.data.objects.remove(old, do_unlink=True)

            if hasattr(bpy.ops.wm, "stl_import"):
                bpy.ops.wm.stl_import(filepath=stl_path)
            else:
                bpy.ops.import_mesh.stl(filepath=stl_path)
            obj = context.active_object
            if obj:
                obj.name = "Bionic_Bone_Organ"
                bpy.ops.object.shade_smooth()
            self.report({'INFO'}, f"Zaimportowano: {stl_path}")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Błąd połączenia z BioTopo ({e})")
            return {'CANCELLED'}


class BIOTOPO_OT_voxel_organic(bpy.types.Operator):
    bl_idname = "biotopo.voxel_organic"
    bl_label = "Organiczny Voxel Remesh + Smooth"
    bl_description = "Wygładza strukturę kostną w Blenderze przy zachowaniu ciągłości siatki pod druk 3D"

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Zaznacz obiekt siatki (Mesh)")
            return {'CANCELLED'}
        rem = obj.modifiers.new(name="BioTopo_VoxelRemesh", type='REMESH')
        rem.mode = 'VOXEL'
        min_dim = min(max(float(d), 0.1) for d in obj.dimensions) if any(obj.dimensions) else 10.0
        rem.voxel_size = max(0.25, min(2.5, min_dim * 0.04))
        mod = obj.modifiers.new(name="BioTopo_Smooth", type='CORRECTIVE_SMOOTH')
        mod.iterations = 12
        mod.use_only_smooth = True
        bpy.ops.object.shade_smooth()
        self.report({'INFO'}, "Dodano organiczny Voxel Remesh + wygładzanie BioTopo_Smooth")
        return {'FINISHED'}


class BIOTOPO_OT_open_webui(bpy.types.Operator):
    bl_idname = "biotopo.open_webui"
    bl_label = "Otwórz Centrum Dowodzenia AI (Web UI)"

    def execute(self, context):
        webbrowser.open(_get_api_base())
        return {'FINISHED'}


class BIOTOPO_PT_main_panel(bpy.types.Panel):
    bl_label = "BioTopo AI Studio"
    bl_idname = "BIOTOPO_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'BioTopo AI'

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Bionika & Prawo Wolffa", icon='BONE_DATA')
        box.operator("biotopo.sync_latest", icon='IMPORT')
        box.operator("biotopo.voxel_organic", icon='MOD_REMESH')
        layout.separator()
        layout.operator("biotopo.open_webui", icon='URL')


classes = (
    BIOTOPO_OT_sync_latest,
    BIOTOPO_OT_voxel_organic,
    BIOTOPO_OT_open_webui,
    BIOTOPO_PT_main_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
'''


def _find_blender_bin() -> str:
    found = shutil.which("blender")
    if found:
        return found

    candidates: List[Path] = []
    if sys.platform == "win32":
        prog_files = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for pf in prog_files:
            if not pf:
                continue
            bf_root = Path(pf) / "Blender Foundation"
            if bf_root.is_dir():
                for bdir in sorted(bf_root.glob("Blender*"), reverse=True):
                    candidates.append(bdir / "blender.exe")
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/Blender.app/Contents/MacOS/Blender"),
            Path("/opt/homebrew/bin/blender"),
        ])
    else:
        candidates.extend([
            Path.home() / ".local" / "bin" / "blender",
            Path("/usr/local/bin/blender"),
            Path("/usr/bin/blender"),
        ])

    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return str(candidates[0]) if candidates else "blender"


def _get_blender_config_root() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / "Blender Foundation" / "Blender"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Blender"
    return Path.home() / ".config" / "blender"


class BlenderBridge:
    """Manages Blender 4.2 LTS scene creation, organic PBR shaders, and addon installation."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.blender_bin = _find_blender_bin()
        self._addon_installed = False

    def is_available(self) -> bool:
        return os.path.exists(self.blender_bin)

    def _ensure_addon_installed(self) -> None:
        if not self._addon_installed:
            try:
                self.install_addon()
                self._addon_installed = True
            except Exception:
                pass

    def _discover_blender_version_dirs(self) -> List[Path]:
        """Discover installed Blender version config directories dynamically."""
        blender_root = _get_blender_config_root()
        version_dirs: List[Path] = []
        if blender_root.is_dir():
            for entry in sorted(blender_root.iterdir()):
                if entry.is_dir() and re.match(r"^\d+\.\d+$", entry.name):
                    version_dirs.append(entry)
        if version_dirs:
            return version_dirs

        detected_ver: Optional[str] = None
        if self.is_available():
            try:
                proc = subprocess.run(
                    [self.blender_bin, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                m = re.search(r"Blender\s+(\d+\.\d+)", proc.stdout or "")
                if m:
                    detected_ver = m.group(1)
            except Exception:
                detected_ver = None
        return [blender_root / (detected_ver or "4.2")]

    def install_addon(self) -> Path:
        """Install BioTopo AI Panel into discovered Blender startup/addons directories."""
        last_addon_path: Optional[Path] = None
        for ver_dir in self._discover_blender_version_dirs():
            startup_dir = ver_dir / "scripts" / "startup"
            addons_dir = ver_dir / "scripts" / "addons"
            startup_dir.mkdir(parents=True, exist_ok=True)
            addons_dir.mkdir(parents=True, exist_ok=True)

            addon_path = addons_dir / "biotopo_blender_addon.py"
            startup_path = startup_dir / "biotopo_autostart.py"
            addon_path.write_text(BLENDER_ADDON_CODE, encoding="utf-8")
            startup_path.write_text(BLENDER_ADDON_CODE, encoding="utf-8")
            last_addon_path = addon_path
        assert last_addon_path is not None
        return last_addon_path

    def build_blender_scene(
        self,
        spec: BionicSpec,
        stl_path: Path,
        output_dir: Path,
        install_user_integration: bool = False,
    ) -> Dict[str, Any]:
        """Run Blender headless to create a ready-to-edit .blend file with Cortical Bone PBR shader."""
        output_dir.mkdir(parents=True, exist_ok=True)
        safe_proj = re.sub(r"[^A-Za-z0-9_.-]+", "_", spec.project_name).strip("_") or "Bionic_Part"
        blend_path = output_dir / f"{safe_proj}.blend"
        if blend_path.exists():
            blend_path.unlink()
        script_path = output_dir / "_build_blender.py"
        spec_json = json.dumps(spec.model_dump(), ensure_ascii=False)
        max_dim = max([float(v) for v in spec.bounding_box_mm] or [140.0])
        cam_scale = max(1.0, max_dim / 140.0)

        script_content = f'''# Auto-generated Blender 4.2 Studio Builder for BioTopo
import json
import sys
import math
import bpy
import mathutils

spec = json.loads({repr(spec_json)})
stl_path = {repr(str(stl_path))}
blend_path = {repr(str(blend_path))}

# Clear default objects
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)

# Import Bionic STL Mesh
if hasattr(bpy.ops.wm, "stl_import"):
    bpy.ops.wm.stl_import(filepath=stl_path)
else:
    bpy.ops.import_mesh.stl(filepath=stl_path)
bionic_obj = bpy.context.active_object
if bionic_obj is None or bionic_obj.type != 'MESH':
    mesh_objs = [o for o in bpy.data.objects if o.type == 'MESH']
    bionic_obj = mesh_objs[0] if mesh_objs else None
if bionic_obj is None or len(bionic_obj.data.vertices) == 0:
    print("ERROR: Brak zaimportowanej siatki STL", file=sys.stderr)
    sys.exit(1)

bpy.context.view_layer.objects.active = bionic_obj
bionic_obj.name = "Bionic_Bone_Organ"
bpy.ops.object.shade_smooth()

# Add corrective smooth modifier (non-destructive)
mod = bionic_obj.modifiers.new(name="Organic_Smooth", type='CORRECTIVE_SMOOTH')
mod.iterations = 6
mod.use_only_smooth = True

# Create Biomimetic Bone / Titanium Material
mat_bone = bpy.data.materials.new(name="Cortical_Bone_PBR")
mat_bone.use_nodes = True
bsdf = mat_bone.node_tree.nodes.get("Principled BSDF")
if bsdf:
    bsdf.inputs["Base Color"].default_value = (0.89, 0.86, 0.78, 1.0)  # Ivory Cortical Bone
    bsdf.inputs["Roughness"].default_value = 0.34
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = 0.15
bionic_obj.data.materials.append(mat_bone)

# Create Functional Zones & Keep-Out Reference Helper Collections
iface_col = bpy.data.collections.new("Mechanical_Interfaces")
bpy.context.scene.collection.children.link(iface_col)
keepout_col = bpy.data.collections.new("KeepOut_Reference_Zones")
bpy.context.scene.collection.children.link(keepout_col)

mat_anchor = bpy.data.materials.new(name="Anchor_Zone_Mat")
mat_anchor.use_nodes = True
mat_anchor.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.1, 0.8, 0.45, 0.4)

mat_load = bpy.data.materials.new(name="Load_Zone_Mat")
mat_load.use_nodes = True
mat_load.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.95, 0.45, 0.1, 0.4)

mat_keepout = bpy.data.materials.new(name="KeepOut_Ref_Mat")
mat_keepout.use_nodes = True
mat_keepout.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.85, 0.2, 0.35, 0.3)

for z in spec.get("zones", []):
    role = z.get("role", "")
    if role not in ("anchor", "ground_contact", "load", "keep_out"):
        continue
    cx, cy, cz = [float(v) for v in z.get("center", [0, 0, 0])]
    r = max(0.5, float(z.get("radius", 5.0)))
    hr = float(z.get("hole_radius", 0.0))
    h = max(0.5, float(z.get("height", 8.0)))
    shape = z.get("shape", "cylinder")
    axis = z.get("axis", "z")
    if shape == "box":
        ry = hr if hr > 0.2 else r
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(cx, cy, cz))
        z_obj = bpy.context.active_object
        z_obj.scale = (2.0 * r, 2.0 * ry, h)
    elif shape in ("sphere", "ellipsoid", "dome"):
        ry = (hr if hr > 0.2 else r) if shape != "sphere" else r
        rz = (h * 0.5) if shape != "sphere" else r
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(cx, cy, cz))
        z_obj = bpy.context.active_object
        z_obj.scale = (r, ry, rz)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, location=(cx, cy, cz))
        z_obj = bpy.context.active_object
        if axis == "x":
            z_obj.rotation_euler = (0.0, math.pi * 0.5, 0.0)
        elif axis == "y":
            z_obj.rotation_euler = (math.pi * 0.5, 0.0, 0.0)
    z_obj.name = f"{{role}}_{{z.get('name', 'zone')}}"
    z_obj.display_type = 'WIRE'
    if role == "keep_out":
        z_obj.data.materials.append(mat_keepout)
        target_col = keepout_col
    else:
        z_obj.data.materials.append(mat_load if role == "load" else mat_anchor)
        target_col = iface_col
    for col in list(z_obj.users_collection):
        col.objects.unlink(z_obj)
    target_col.objects.link(z_obj)

# Compute bounding box center of imported mesh for camera & lighting framing
bpy.context.view_layer.update()
world_corners = [bionic_obj.matrix_world @ mathutils.Vector(c) for c in bionic_obj.bound_box]
bbox_ctr = sum(world_corners, mathutils.Vector((0.0, 0.0, 0.0))) / 8.0

# Studio Lighting & Camera scaled to prototype bounds and aimed at bbox_ctr
cam_scale = {cam_scale:.4f}
light_data = bpy.data.lights.new(name="Key_Light", type='AREA')
light_data.energy = 80000 * (cam_scale ** 2)
light_data.size = 120 * cam_scale
light_obj = bpy.data.objects.new(name="Key_Light", object_data=light_data)
light_obj.location = bbox_ctr + mathutils.Vector((110 * cam_scale, -120 * cam_scale, 140 * cam_scale))
bpy.context.scene.collection.objects.link(light_obj)

target_empty = bpy.data.objects.new("Cam_Target", None)
target_empty.location = bbox_ctr
bpy.context.scene.collection.objects.link(target_empty)

cam_data = bpy.data.cameras.new(name="Studio_Camera")
cam_data.clip_end = max(1000.0, 2000.0 * cam_scale)
cam_obj = bpy.data.objects.new("Studio_Camera", cam_data)
cam_obj.location = bbox_ctr + mathutils.Vector((135 * cam_scale, -145 * cam_scale, 95 * cam_scale))
track = cam_obj.constraints.new(type='TRACK_TO')
track.target = target_empty
track.track_axis = 'TRACK_NEGATIVE_Z'
track.up_axis = 'UP_Y'
bpy.context.scene.collection.objects.link(cam_obj)
bpy.context.scene.camera = cam_obj

# Save .blend file
bpy.ops.wm.save_as_mainfile(filepath=blend_path)
print("BLENDER_BUILD_OK")
'''
        script_path.write_text(script_content, encoding="utf-8")

        if not self.is_available():
            return {"status": "unavailable", "message": "Brak pliku wykonywalnego blender"}

        if install_user_integration:
            self._ensure_addon_installed()
        try:
            proc = subprocess.run(
                [self.blender_bin, "--background", "--python", str(script_path)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            ok = (
                proc.returncode == 0
                and "BLENDER_BUILD_OK" in (proc.stdout or "")
                and blend_path.exists()
            )
            if ok:
                return {
                    "status": "ok",
                    "blend_path": str(blend_path),
                    "stdout": proc.stdout[-400:] if proc.stdout else "",
                }
            err_msg = (proc.stderr or proc.stdout or f"Blender zakończył się kodem {proc.returncode}").strip()
            return {
                "status": "error",
                "blend_path": None,
                "error": err_msg[-600:],
                "stdout": proc.stdout[-400:] if proc.stdout else "",
                "stderr": proc.stderr[-400:] if proc.stderr else "",
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "error",
                "blend_path": None,
                "error": "Przekroczono limit czasu generowania sceny Blender (120 s) dla dużego modelu.",
            }

    def launch_gui(self, blend_path: Path) -> Dict[str, Any]:
        """Launch Blender 4.2 LTS desktop GUI with the generated .blend file."""
        if not self.is_available():
            return {"status": "error", "message": f"Nie znaleziono Blendera w {self.blender_bin}"}
        self._ensure_addon_installed()
        cmd = [self.blender_bin]
        if blend_path.exists():
            cmd.append(str(blend_path))
        popen_kwargs: Dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )
        else:
            popen_kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **popen_kwargs)
        return {"status": "launched", "command": " ".join(cmd)}
