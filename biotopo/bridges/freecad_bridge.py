"""FreeCAD 1.1 Bridge: Parametric B-Rep Interfaces (.STEP / .FCStd) + Macro Installation."""

from __future__ import annotations
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from biotopo.models import BionicSpec

logger = logging.getLogger(__name__)


def _find_freecad_bin(cmd_mode: bool = False) -> str:
    names = ["freecadcmd", "FreeCADCmd"] if cmd_mode else ["freecad", "FreeCAD"]
    for name in names:
        found = shutil.which(name)
        if found:
            return found

    candidates: list[Path] = []
    if sys.platform == "win32":
        prog_files = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        exe_name = "freecadcmd.exe" if cmd_mode else "freecad.exe"
        for pf in prog_files:
            if not pf:
                continue
            pf_path = Path(pf)
            if pf_path.is_dir():
                for fc_dir in sorted(pf_path.glob("FreeCAD*"), reverse=True):
                    candidates.append(fc_dir / "bin" / exe_name)
    elif sys.platform == "darwin":
        bin_name = "FreeCADCmd" if cmd_mode else "FreeCAD"
        candidates.extend([
            Path(f"/Applications/FreeCAD.app/Contents/MacOS/{bin_name}"),
            Path(f"/Applications/FreeCAD.app/Contents/Resources/bin/{bin_name.lower()}"),
            Path(f"/opt/homebrew/bin/{bin_name.lower()}"),
        ])
    else:
        bin_name = "freecadcmd" if cmd_mode else "freecad"
        candidates.extend([
            Path.home() / ".local" / "bin" / bin_name,
            Path(f"/usr/local/bin/{bin_name}"),
            Path(f"/usr/bin/{bin_name}"),
        ])

    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return str(candidates[0]) if candidates else names[0]


def _get_freecad_macro_dir() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / "FreeCAD" / "Macro"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "FreeCAD" / "Macro"
    return Path.home() / ".local" / "share" / "FreeCAD" / "Macro"


class FreeCADBridge:
    """Manages headless FreeCAD B-Rep generation, STEP export, and GUI launching."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.freecad_bin = _find_freecad_bin(cmd_mode=False)
        self.freecadcmd_bin = _find_freecad_bin(cmd_mode=True)
        self._macro_installed = False

    def is_available(self) -> bool:
        return os.path.exists(self.freecadcmd_bin)

    def _ensure_macro_installed(self) -> None:
        if not self._macro_installed:
            try:
                self.install_freecad_macro()
                self._macro_installed = True
            except Exception:
                logger.warning("Failed to install FreeCAD macro", exc_info=True)

    def install_freecad_macro(self) -> Optional[Path]:
        """Install BioTopo Studio Macro into user's FreeCAD Macro directory."""
        macro_dir = _get_freecad_macro_dir()
        macro_dir.mkdir(parents=True, exist_ok=True)
        macro_path = macro_dir / "BioTopo_Studio.FCMacro"

        macro_code = '''# -*- coding: utf-8 -*-
# BioTopo Studio - FreeCAD 1.1 Integration Macro
import json
import os
import urllib.request
import webbrowser
import FreeCAD
import Mesh

API_URL = (os.environ.get("BIOTOPO_SERVER_URL", "http://127.0.0.1:8080") or "http://127.0.0.1:8080").strip().rstrip("/")
API_KEY = os.environ.get("BIOTOPO_API_KEY", "").strip()

def _api_headers():
    return {"X-API-Key": API_KEY} if API_KEY else {}

def sync_latest_from_biotopo():
    try:
        req_obj = urllib.request.Request(f"{API_URL}/api/state", headers=_api_headers())
        req = urllib.request.urlopen(req_obj, timeout=3.0)
        data = json.loads(req.read().decode("utf-8"))
        stl_path = data.get("solver_meta", {}).get("stl_path")
        if stl_path:
            doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("BioTopo_Part")
            Mesh.insert(stl_path, doc.Name)
            doc.recompute()
            FreeCAD.Console.PrintMessage(f"[BioTopo] Zaimportowano model bioniczny: {stl_path}\\n")
        else:
            webbrowser.open(API_URL)
    except Exception as e:
        FreeCAD.Console.PrintWarning(f"[BioTopo] Otwieranie panelu Web UI ({e})...\\n")
        webbrowser.open(API_URL)

sync_latest_from_biotopo()
'''
        macro_path.write_text(macro_code, encoding="utf-8")
        return macro_path

    def build_cad_project(
        self,
        spec: BionicSpec,
        stl_path: Path,
        output_dir: Path,
        install_user_integration: bool = False,
    ) -> Dict[str, Any]:
        """Run freecadcmd to create a parametric .FCStd project and .STEP mechanical interfaces."""
        output_dir.mkdir(parents=True, exist_ok=True)
        safe_proj = re.sub(r"[^A-Za-z0-9_.-]+", "_", spec.project_name).strip("_") or "Bionic_Part"
        fcstd_path = output_dir / f"{safe_proj}.FCStd"
        step_path = output_dir / f"{safe_proj}_interfaces.step"
        for stale in (fcstd_path, step_path):
            if stale.exists():
                stale.unlink()
        script_path = output_dir / "_build_freecad.py"

        spec_json = json.dumps(spec.model_dump(), ensure_ascii=False)

        script_content = f'''# Auto-generated FreeCAD 1.1 Headless Script for BioTopo Studio
import json
import re
import sys
import FreeCAD
import Part
import Mesh

spec = json.loads({repr(spec_json)})
stl_path = {repr(str(stl_path))}
fcstd_path = {repr(str(fcstd_path))}
step_path = {repr(str(step_path))}

doc_name = re.sub(r"[^A-Za-z0-9_]+", "_", {repr(safe_proj)}).strip("_") or "BioTopo_Part"
if doc_name[0].isdigit():
    doc_name = "B_" + doc_name
doc = FreeCAD.newDocument(doc_name)

# Main Bionic Mesh first so it is the centerpiece in FreeCAD
mesh_obj = doc.addObject("Mesh::Feature", "Bionic_Main_Structure")
mesh_obj.Label = f"Bionic_{{spec['project_name']}}"
mesh_obj.Mesh = Mesh.Mesh(stl_path)

# Create B-Rep mechanical interfaces for solid anchors/loads and reference helpers for keep_out zones
interface_group = doc.addObject("App::DocumentObjectGroup", "BRep_Interfejsy_Nosne")
keepout_group = doc.addObject("App::DocumentObjectGroup", "Strefy_KeepOut_Ref")
interface_shapes = []

for z in spec["zones"]:
    if z["role"] not in ("anchor", "ground_contact", "load", "keep_out"):
        # Do not clutter the 3D view with solid gray cylinders for empty room cavities or window openings
        continue

    cx, cy, cz = z["center"]
    r = float(z["radius"])
    hr = float(z["hole_radius"])
    h = float(z["height"])
    axis_name = z["axis"]

    if z["shape"] == "sphere":
        outer = Part.makeSphere(r, FreeCAD.Vector(cx, cy, cz))
    elif z["shape"] == "ellipsoid":
        ry = hr if hr > 0.2 else r
        rz = max(h * 0.5, 1.0)
        sph = Part.makeSphere(1.0)
        mat = FreeCAD.Matrix()
        mat.scale(r, ry, rz)
        outer = sph.transformGeometry(mat)
        outer.translate(FreeCAD.Vector(cx, cy, cz))
    elif z["shape"] == "dome":
        ry = hr if hr > 0.2 else r
        rz = max(h, 1.0)
        sph = Part.makeSphere(1.0)
        hemi = sph.cut(Part.makeBox(4.0, 4.0, 2.0, FreeCAD.Vector(-2.0, -2.0, -2.0)))
        mat = FreeCAD.Matrix()
        mat.scale(r, ry, rz)
        outer = hemi.transformGeometry(mat)
        outer.translate(FreeCAD.Vector(cx, cy, cz - h * 0.5))
    elif z["shape"] == "box":
        ry = hr if hr > 0.2 else r
        outer = Part.makeBox(2 * r, 2 * ry, h, FreeCAD.Vector(cx - r, cy - ry, cz - h * 0.5))
    else:
        if axis_name == "x":
            base_pt = FreeCAD.Vector(cx - h*0.5, cy, cz)
            dir_vec = FreeCAD.Vector(1, 0, 0)
        elif axis_name == "y":
            base_pt = FreeCAD.Vector(cx, cy - h*0.5, cz)
            dir_vec = FreeCAD.Vector(0, 1, 0)
        else:
            base_pt = FreeCAD.Vector(cx, cy, cz - h*0.5)
            dir_vec = FreeCAD.Vector(0, 0, 1)

        outer = Part.makeCylinder(r, h, base_pt, dir_vec)
        if z["role"] != "keep_out" and 0.05 < hr < r - 0.1:
            hole = Part.makeCylinder(hr, h + 4.0, base_pt - dir_vec * 2.0, dir_vec)
            outer = outer.cut(hole)

    raw_label = f"{{z['role']}}_{{z['name']}}"
    safe_obj_name = re.sub(r"[^A-Za-z0-9_]+", "_", raw_label).strip("_") or "Zone"
    if safe_obj_name[0].isdigit():
        safe_obj_name = "Z_" + safe_obj_name
    obj = doc.addObject("Part::Feature", safe_obj_name)
    obj.Label = raw_label
    obj.Shape = outer
    if z["role"] == "keep_out":
        if getattr(obj, "ViewObject", None) is not None:
            try:
                obj.ViewObject.DisplayMode = "Wireframe"
                obj.ViewObject.Transparency = 75
            except Exception as exc:
                FreeCAD.Console.PrintWarning("ViewObject styling failed: %s\\n" % exc)
        keepout_group.addObject(obj)
    else:
        interface_group.addObject(obj)
        interface_shapes.append(outer)

if interface_shapes:
    compound = Part.makeCompound(interface_shapes)
    compound.exportStep(step_path)
else:
    # Fallback: export mesh shell B-Rep when no load/anchor interface zones exist
    try:
        if mesh_obj.Mesh.CountFacets <= 30000:
            fallback_shape = Part.Shape()
            fallback_shape.makeShapeFromMesh(mesh_obj.Mesh.Topology, 0.1)
            fallback_shape.exportStep(step_path)
    except Exception as _step_exc:
        FreeCAD.Console.PrintWarning(f"[BioTopo] Pominięto STEP fallback: {{_step_exc}}\\n")

doc.recompute()
doc.saveAs(fcstd_path)
print("FREECAD_BUILD_OK")
'''
        script_path.write_text(script_content, encoding="utf-8")

        if not self.is_available():
            return {"status": "unavailable", "message": "Brak pliku wykonywalnego freecadcmd"}

        if install_user_integration:
            self._ensure_macro_installed()
        try:
            proc = subprocess.run(
                [self.freecadcmd_bin, str(script_path)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            ok = (
                proc.returncode == 0
                and "FREECAD_BUILD_OK" in (proc.stdout or "")
                and fcstd_path.exists()
            )
            if ok:
                has_interfaces = any(z.role in ("anchor", "ground_contact", "load") for z in spec.zones)
                return {
                    "status": "ok",
                    "fcstd_path": str(fcstd_path),
                    "step_path": str(step_path) if step_path.exists() else None,
                    "has_interfaces": has_interfaces,
                    "stdout": proc.stdout[-400:] if proc.stdout else "",
                }
            err_msg = (proc.stderr or proc.stdout or f"FreeCAD zakończył się kodem {proc.returncode}").strip()
            return {
                "status": "error",
                "fcstd_path": None,
                "step_path": None,
                "error": err_msg[-600:],
                "stdout": proc.stdout[-400:] if proc.stdout else "",
                "stderr": proc.stderr[-400:] if proc.stderr else "",
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "error",
                "fcstd_path": None,
                "step_path": None,
                "error": "Przekroczono limit czasu generowania projektu FreeCAD/STEP (120 s) dla dużego modelu.",
            }

    def build_body_step(
        self,
        stl_path: Path,
        output_dir: Path,
        project_name: str = "Bionic_Part",
        max_faces: int = 20000,
        timeout_s: int = 180,
        step_mode: Optional[str] = None,
        spec: Optional[BionicSpec] = None,
    ) -> Dict[str, Any]:
        """Export the whole printed body as a faceted STEP solid.

        Large meshes are decimated to `max_faces` first (faceted STEP grows ~1 kB per triangle).
        The legacy `step_mode="smooth_nurbs"` option was removed in v1.4.1; if passed, this
        method returns the faceted STEP with `"smooth_nurbs removed in 1.4.1"` in `warning`.
        """
        _ = spec
        res = self._build_body_step_faceted(stl_path, output_dir, project_name, max_faces, timeout_s)
        if str(step_mode or "").strip().lower() == "smooth_nurbs":
            note = "smooth_nurbs removed in 1.4.1"
            res["warning"] = f"{res['warning']} {note}" if res.get("warning") else note
        return res

    def _build_body_step_faceted(
        self,
        stl_path: Path,
        output_dir: Path,
        project_name: str = "Bionic_Part",
        max_faces: int = 20000,
        timeout_s: int = 180,
    ) -> Dict[str, Any]:
        """Faceted body STEP (mesh -> B-rep triangles)."""
        output_dir.mkdir(parents=True, exist_ok=True)
        safe_proj = re.sub(r"[^A-Za-z0-9_.-]+", "_", project_name).strip("_") or "Bionic_Part"
        step_path = output_dir / f"{safe_proj}_body.step"
        if step_path.exists():
            step_path.unlink()
        if not self.is_available():
            return {"status": "unavailable", "message": "Brak pliku wykonywalnego freecadcmd"}
        script_path = output_dir / "_build_body_step.py"
        script_path.write_text(
            f"""# Auto-generated: STL body -> STEP solid (BioTop)
import FreeCAD, Mesh, Part
m = Mesh.Mesh({str(stl_path)!r})
n0 = m.CountFacets
if n0 > {int(max_faces)}:
    red = 1.0 - float({int(max_faces)}) / float(n0)
    try:
        m.decimate(0.5, red)
    except Exception as exc:
        FreeCAD.Console.PrintWarning("decimate(0.5, red) failed, retrying: %s\\n" % exc)
        try:
            m.decimate({int(max_faces)})
        except Exception as exc2:
            FreeCAD.Console.PrintWarning("decimate failed: %s\\n" % exc2)
shape = Part.Shape()
shape.makeShapeFromMesh(m.Topology, 0.05)
try:
    shape = shape.removeSplitter() if len(shape.Faces) < 4000 else shape
except Exception as exc:
    FreeCAD.Console.PrintWarning("removeSplitter failed: %s\\n" % exc)
body = shape
solid_ok = 0
try:
    shells = shape.Shells or [Part.Shell(shape.Faces)]
    solids = [Part.Solid(sh) for sh in shells if sh.isClosed()]
    if solids:
        body = solids[0] if len(solids) == 1 else Part.makeCompound(solids)
        solid_ok = 1
except Exception as exc:
    FreeCAD.Console.PrintWarning("solid build failed, exporting shell: %s\\n" % exc)
body.exportStep({str(step_path)!r})
print("BODY_STEP_OK faces_in=%d faces_out=%d solid=%s solid_ok=%d" % (n0, m.CountFacets, body.ShapeType, solid_ok))
""",
            encoding="utf-8",
        )
        try:
            proc = subprocess.run([self.freecadcmd_bin, str(script_path)], capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return {"status": "error", "step_path": None, "error": f"Przekroczono limit czasu eksportu STEP bryły ({timeout_s} s)."}
        out = proc.stdout or ""
        ok = proc.returncode == 0 and "BODY_STEP_OK" in out and step_path.exists()
        info = next((ln for ln in out.splitlines() if "BODY_STEP_OK" in ln), "")
        if ok:
            res = {"status": "ok", "step_path": str(step_path), "info": info.replace("BODY_STEP_OK", "").strip()}
            if "solid_ok=1" not in info:
                res["warning"] = "Siatka nie jest zamknięta — STEP zawiera powłokę (shell), nie bryłę."
            return res
        return {"status": "error", "step_path": None, "error": ((proc.stderr or out) or f"kod {proc.returncode}")[-600:]}

    def launch_gui(self, fcstd_path: Path) -> Dict[str, Any]:
        """Launch FreeCAD 1.1 desktop application with the generated project."""
        if not os.path.exists(self.freecad_bin):
            return {"status": "error", "message": f"Nie znaleziono FreeCAD w {self.freecad_bin}"}
        self._ensure_macro_installed()
        cmd = [self.freecad_bin]
        if fcstd_path.exists():
            cmd.append(str(fcstd_path))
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
