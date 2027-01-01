"""A body built outside BioTop (by an AI agent, a script or another CAD): read it, examine it, never change it silently.

`load_body` turns STL / OBJ / GLB / 3MF bytes into one mesh in millimetres with Z up, and a report:
  operations  everything done to the numbers of the file (unit conversion, axis turn, merging equal vertices, repairs)
  problems    reasons why the body cannot be checked yet (open surface, parts overlapping, size not as announced)
  notices     things worth knowing that do not stop the check (several pieces, cavities, odd size, declared units)
Repairs happen only when named in `repair`, and each one is reported with numbers before and after.

The file is untrusted: size, face and instance limits are checked before anything is expanded, external references are
never followed, XML with a document type is refused, and nothing from the file is executed.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import struct
import uuid
import zipfile
from array import array
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import trimesh

from biotopo.notices import notice, pl_num

FORMATS = ("stl", "obj", "glb", "3mf")
UNITS_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}
REPAIRS = ("union", "fill_holes", "fix_normals")
MAX_BYTES = 150 * 1024 * 1024
MAX_FACES = 3_000_000
MAX_EXTENT_MM = 2_000_000.0                      # 2 km
_UNIT_NAMES = {"micron": 1e-3, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}


class BodyError(ValueError):
    """The file cannot be read as a body; the message is bilingual: args = (pl, en)."""

    def __init__(self, pl: str, en: str) -> None:
        super().__init__(f"{pl} / {en}")
        self.pl, self.en = pl, en


# ------------------------------------------------------------------------------------------- files
def file_roots(workspace: Path) -> List[Path]:
    """Folders from which the server may read a file given by path: its own workspace and BIOTOPO_FILE_ROOTS."""
    extra = [p for p in os.getenv("BIOTOPO_FILE_ROOTS", "").split(os.pathsep) if p.strip()]
    return [Path(workspace).resolve()] + [Path(p).expanduser().resolve() for p in extra]


def resolve_allowed(path: str, roots: Iterable[Path]) -> Path:
    """Real path of an existing regular file inside one of `roots` (links are followed first)."""
    p = Path(str(path)).expanduser()
    try:
        real = p.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        real = None
    allowed = [r for r in roots if real is not None and real.is_relative_to(r)]
    if real is None or not allowed or not real.is_file():
        raise BodyError(
            "Nie ma takiego pliku w dozwolonych folderach. Wyślij plik w żądaniu, połóż go w folderze roboczym programu albo dopisz folder do BIOTOPO_FILE_ROOTS.",
            "There is no such file in the allowed folders. Send the file in the request, put it in the program workspace or add its folder to BIOTOPO_FILE_ROOTS.")
    return real


def _too_big(what_pl: str, what_en: str) -> BodyError:
    return BodyError(f"Plik jest za duży: {what_pl}. Uprość siatkę i spróbuj ponownie.", f"The file is too large: {what_en}. Simplify the mesh and try again.")


def _check_faces(n: float) -> None:
    if n > MAX_FACES:
        raise _too_big(f"{n:.3g} trójkątów, limit to {MAX_FACES}", f"{n:.3g} triangles, the limit is {MAX_FACES}")


# ------------------------------------------------------------------------------------------- parsers
def _read_stl(data: bytes) -> trimesh.Trimesh:
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if len(data) == 84 + 50 * n:                                             # binary, the size settles it
            _check_faces(n)
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]), offset=84, count=n)
            v = rec["v"].reshape(-1, 3).astype(np.float64)
            return trimesh.Trimesh(vertices=v, faces=np.arange(len(v)).reshape(-1, 3), process=False)
    if not data.lstrip()[:5].lower() == b"solid":
        raise BodyError("To nie jest poprawny plik STL (liczba trójkątów nie zgadza się z rozmiarem).", "This is not a valid STL file (the triangle count does not match its size).")
    _check_faces(data.lower().count(b"facet normal"))
    return trimesh.load(io.BytesIO(data), file_type="stl_ascii", process=False)


def _read_obj(data: bytes) -> Any:
    _check_faces(data.count(b"\nf ") + data.count(b"\nf\t"))                       # polygons are counted after reading; the file size bounds them
    return trimesh.load(io.BytesIO(data), file_type="obj", process=False, skip_materials=True, resolver=None)


def _instances(children: Dict[Any, List[Any]], own: Dict[Any, float], roots: Sequence[Any]) -> float:
    """Faces after all instances are expanded, without expanding them. A loop in the graph is an error."""
    done: Dict[Any, float] = {}
    active: set = set()

    def visit(root: Any) -> float:
        stack = [(root, False)]
        while stack:
            node, leaving = stack.pop()
            if leaving:
                active.discard(node)
                done[node] = own.get(node, 0.0) + sum(done.get(c, 0.0) for c in children.get(node, ()))
                continue
            if node in done:
                continue
            if node in active:
                raise BodyError("Plik jest uszkodzony: części odwołują się do siebie w kółko.", "The file is broken: its parts refer to each other in a loop.")
            active.add(node)
            stack.append((node, True))
            stack.extend((c, False) for c in children.get(node, ()) if c not in done)
        return done[root]

    return sum(visit(r) for r in roots)


def _read_glb(data: bytes) -> Any:
    bad = BodyError("To nie jest poprawny plik GLB (glTF 2.0).", "This is not a valid GLB file (glTF 2.0).")
    if len(data) < 20 or data[:4] != b"glTF":
        raise bad
    n_json = struct.unpack("<I", data[12:16])[0]
    if 20 + n_json > len(data) or n_json > 20 * 1024 * 1024:
        raise bad
    try:
        head = json.loads(data[20:20 + n_json].decode("utf-8"))
        accessors, meshes, nodes = (list(head.get(k) or []) for k in ("accessors", "meshes", "nodes"))
        if any("uri" in b for b in head.get("buffers") or []):
            raise BodyError("GLB odwołuje się do innych plików. Zapisz wszystko w jednym pliku.", "The GLB refers to other files. Save everything in one file.")
        counts = [float(a["count"]) for a in accessors]
        if any(c < 0 or c > 3 * MAX_FACES for c in counts) or sum(counts) > 12 * MAX_FACES:
            _check_faces(max(counts) + MAX_FACES)
        size = lambda p: counts[p["indices"]] if "indices" in p else counts[p["attributes"]["POSITION"]]              # noqa: E731
        faces = [sum(max(size(p) / (3.0 if p.get("mode", 4) == 4 else 1.0), counts[p["attributes"]["POSITION"]] / 3.0) for p in m["primitives"]) for m in meshes]
        own = {i: faces[nd["mesh"]] for i, nd in enumerate(nodes) if "mesh" in nd}
        kids = {i: list(nd.get("children") or []) for i, nd in enumerate(nodes)}
        scenes = head.get("scenes") or [{"nodes": list(range(len(nodes)))}]
        _check_faces(_instances(kids, own, scenes[int(head.get("scene", 0))].get("nodes") or []))
    except BodyError:
        raise
    except (KeyError, IndexError, TypeError, ValueError, UnicodeDecodeError) as exc:
        raise bad from exc
    return trimesh.load(io.BytesIO(data), file_type="glb", process=False, skip_materials=True, resolver=None)


def _read_3mf(data: bytes) -> Tuple[trimesh.Trimesh, float]:
    """(mesh, millimetres per declared unit). Own reader: instances are counted before they are expanded."""
    import xml.etree.ElementTree as ET

    bad = BodyError("To nie jest poprawny plik 3MF.", "This is not a valid 3MF file.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in zf.infolist() if i.filename.lower().endswith(".model")]
    except zipfile.BadZipFile as exc:
        raise bad from exc
    if not infos or len(infos) > 2000:
        raise bad
    if sum(i.file_size for i in infos) > 2 * MAX_BYTES:
        raise _too_big("po rozpakowaniu ponad 300 MB", "over 300 MB when unpacked")

    objects: Dict[Tuple[str, str], Tuple[np.ndarray, np.ndarray]] = {}
    parts: Dict[Tuple[str, str], List[Tuple[Tuple[str, str], np.ndarray]]] = {}
    build: List[Tuple[Tuple[str, str], np.ndarray]] = []
    unit = 1.0
    local = lambda tag: tag.rsplit("}", 1)[-1]                                    # noqa: E731

    def matrix(text: Optional[str]) -> np.ndarray:
        m = np.eye(4)
        if text:
            m[:, :3] = np.array([float(t) for t in text.split()], dtype=float).reshape(4, 3)
        return m.T                                                               # 3MF writes row vectors

    def ref(attrs: Dict[str, str], here: str) -> Tuple[str, str]:
        where = next((v for k, v in attrs.items() if local(k) == "path"), None)
        return (where.lstrip("/").lower() if where else here), attrs["objectid"]

    root_name = next((i.filename for i in infos if i.filename.lower().endswith("3dmodel.model")), infos[0].filename).lower()
    read = {"vertices": 0}

    class Numbers:
        """Takes only the numbers while the text is being read; no tree is built, so a small file cannot unpack into gigabytes."""

        def __init__(self, here: str) -> None:
            self.here, self.key, self.faces, self.unit = here, None, 0, None
            self.v, self.f = array("d"), array("q")

        def doctype(self, *_a: Any) -> None:
            raise BodyError("3MF zawiera niedozwoloną deklarację XML.", "The 3MF contains a forbidden XML declaration.")

        def start(self, tag: str, attrs: Dict[str, str]) -> None:
            tag = local(tag)
            if tag == "vertex" and self.key:
                read["vertices"] += 1
                if read["vertices"] > 3 * MAX_FACES:
                    raise _too_big(f"ponad {3 * MAX_FACES} wierzchołków", f"more than {3 * MAX_FACES} vertices")
                self.v.extend((float(attrs["x"]), float(attrs["y"]), float(attrs["z"])))
            elif tag == "triangle" and self.key:
                self.faces += 1
                if self.faces > MAX_FACES:
                    raise _too_big(f"ponad {MAX_FACES} trójkątów", f"more than {MAX_FACES} triangles")
                self.f.extend((int(attrs["v1"]), int(attrs["v2"]), int(attrs["v3"])))
            elif tag == "object":
                self.key, self.v, self.f = (self.here, attrs["id"]), array("d"), array("q")
                parts[self.key] = []
            elif tag == "component" and self.key:
                parts[self.key].append((ref(attrs, self.here), matrix(attrs.get("transform"))))
            elif tag == "item" and self.here == root_name:
                build.append((ref(attrs, self.here), matrix(attrs.get("transform"))))
            elif tag == "model":
                if set((attrs.get("requiredextensions") or "").split()) - {"p"}:
                    raise BodyError("Ten plik 3MF używa rozszerzeń, których program nie zna. Zapisz bryłę jako zwykłą siatkę.",
                                    "This 3MF file uses extensions unknown to the program. Save the body as a plain mesh.")
                self.unit = _UNIT_NAMES.get(str(attrs.get("unit") or "millimeter").lower(), 0.0)

        def end(self, tag: str) -> None:
            if local(tag) == "object" and self.key:
                if self.f:
                    objects[self.key] = (np.array(self.v, dtype=float).reshape(-1, 3), np.array(self.f, dtype=np.int64).reshape(-1, 3))
                self.key, self.v, self.f = None, array("d"), array("q")

        def close(self) -> None:
            return None

    try:
        for info in infos:
            take, tail, size = Numbers(info.filename.lower()), b"", 0
            parser = ET.XMLParser(target=take)
            with zf.open(info) as fh:
                while chunk := fh.read(1 << 20):
                    size += len(chunk)
                    seen = tail + chunk
                    if size > info.file_size:
                        raise bad
                    if b"<!DOCTYPE" in seen or b"<!ENTITY" in seen or (size == len(chunk) and b"\x00" in chunk[:200]):
                        raise BodyError("3MF zawiera niedozwoloną deklarację XML.", "The 3MF contains a forbidden XML declaration.")
                    tail = seen[-16:]
                    parser.feed(chunk)
            parser.close()
            if take.here == root_name and take.unit is not None:
                unit = take.unit
    except BodyError:
        raise
    except (ET.ParseError, KeyError, ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise bad from exc
    if unit <= 0.0 or not objects:
        raise bad
    if any(k not in parts for refs in [build, *parts.values()] for k, _m in refs):
        raise BodyError("Plik 3MF odwołuje się do części, której w nim nie ma.", "The 3MF file refers to a part that is not in it.")
    own = {k: max(float(len(f)), len(v) / 3.0) for k, (v, f) in objects.items()}
    _check_faces(_instances({k: [c for c, _m in cs] for k, cs in parts.items()}, own, [k for k, _m in build]))
    vs, fs, base, steps = [], [], 0, 0
    stack = list(build)
    while stack:
        key, m = stack.pop()
        steps += 1
        if steps > 200_000:
            raise _too_big("ponad 200 tys. powtórzeń części", "more than 200,000 repeated parts")
        if key in objects:
            v, f = objects[key]
            if len(f) and (f.min() < 0 or f.max() >= len(v)):
                raise bad
            vs.append(v @ m[:3, :3].T + m[:3, 3])
            fs.append((f if np.linalg.det(m[:3, :3]) > 0 else f[:, ::-1]) + base)
            base += len(v)
        stack.extend((c, m @ mc) for c, mc in parts.get(key, ()))
    if not fs:
        raise bad
    return trimesh.Trimesh(vertices=np.concatenate(vs), faces=np.concatenate(fs), process=False), unit


def _parse(data: bytes, fmt: str) -> Tuple[trimesh.Trimesh, Optional[float]]:
    if len(data) > MAX_BYTES:
        raise _too_big(f"ma ponad {MAX_BYTES // 1048576} MB", f"it is over {MAX_BYTES // 1048576} MB")
    declared: Optional[float] = None
    try:
        if fmt == "3mf":
            obj, declared = _read_3mf(data)
        else:
            obj = {"stl": _read_stl, "obj": _read_obj, "glb": _read_glb}[fmt](data)
        if isinstance(obj, trimesh.Scene):
            _check_faces(sum(len(obj.geometry[obj.graph[n][1]].faces) for n in obj.graph.nodes_geometry
                             if hasattr(obj.geometry[obj.graph[n][1]], "faces")))
            obj = obj.to_mesh()
    except (BodyError, MemoryError):
        raise
    except Exception as exc:  # a broken file must end with a message, whatever the parser stumbled over
        raise BodyError(f"Nie udało się odczytać pliku {fmt.upper()} ({type(exc).__name__}).", f"The {fmt.upper()} file could not be read ({type(exc).__name__}).") from exc
    if not isinstance(obj, trimesh.Trimesh) or len(obj.faces) == 0:
        raise BodyError("W pliku nie ma żadnej siatki trójkątów.", "The file contains no triangle mesh.")
    _check_faces(len(obj.faces))
    mesh = trimesh.Trimesh(vertices=np.asarray(obj.vertices, dtype=np.float64), faces=np.asarray(obj.faces, dtype=np.int64), process=False)
    if mesh.faces.min() < 0 or mesh.faces.max() >= len(mesh.vertices):
        raise BodyError("Trójkąty w pliku wskazują nieistniejące wierzchołki.", "Triangles in the file point to vertices that do not exist.")
    if not np.isfinite(mesh.vertices).all():
        raise BodyError("Plik ma wierzchołki o nieskończonych współrzędnych.", "The file has vertices with non-finite coordinates.")
    return mesh, declared


# ------------------------------------------------------------------------------------------- examination
def edge_defects(faces: np.ndarray) -> Tuple[int, int, int]:
    """(open edges, edges whose triangles are turned against each other, edges shared by more than two triangles).

    (0, 0, any) = the surface encloses a volume; the third number tells where parts only touch along a line.
    """
    f = np.asarray(faces, dtype=np.int64)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    if len(f) == 0:
        return 0, 0, 0
    e = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    lo, hi = e.min(1), e.max(1)
    key = lo * (int(f.max()) + 1) + hi
    _u, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    turn = np.bincount(inv, weights=np.where(e[:, 0] == lo, 1.0, -1.0))
    is_open = cnt % 2 == 1
    return int(is_open.sum()), int((~is_open & (np.abs(turn) > 0.5)).sum()), int((cnt > 2).sum())


def flat_sheets(mesh: trimesh.Trimesh) -> int:
    """Triangles that lie back to back with nothing between them and end in a free rim: a sheet without thickness, though every edge has two sides.

    Two bodies touching with a whole face also have such pairs, but there the rim belongs to their other faces too. Crumbs far below the size of the body are not counted.
    """
    f = np.asarray(mesh.faces, dtype=np.int64)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    if len(f) == 0:
        return 0
    _u, same, many = np.unique(np.sort(f, axis=1), axis=0, return_inverse=True, return_counts=True)
    same = same.reshape(-1)
    if many.max() < 2:
        return 0
    e = np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    key = e[:, 0] * (int(f.max()) + 1) + e[:, 1]
    order = np.argsort(key, kind="stable")
    first = np.flatnonzero(np.r_[True, np.diff(key[order]) != 0])
    two = first[np.diff(np.r_[first, len(order)]) == 2]
    a, b = order[two] // 3, order[two + 1] // 3
    rim = np.unique(np.r_[a[same[a] == same[b]], b[same[a] == same[b]]])
    if len(rim) == 0:
        return 0
    v = np.asarray(mesh.vertices, dtype=np.float64)
    area = 0.5 * np.linalg.norm(np.cross(v[f[rim, 1]] - v[f[rim, 0]], v[f[rim, 2]] - v[f[rim, 0]]), axis=1).sum()
    return int(len(rim)) if math.sqrt(area) > 1e-4 * float(np.max(mesh.extents)) else 0


def _pieces(mesh: trimesh.Trimesh) -> Tuple[np.ndarray, np.ndarray]:
    """(label of every face, signed volume of every surface connected through edges; a shared corner joins nothing)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    f = np.asarray(mesh.faces, dtype=np.int64)
    e = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    _u, edge = np.unique(e.min(1) * (int(f.max()) + 1) + e.max(1), return_inverse=True)
    n = len(f) + int(edge.max()) + 1
    _k, lab = connected_components(coo_matrix((np.ones(len(edge), np.int8), (np.repeat(np.arange(len(f)), 3), len(f) + edge)), shape=(n, n)), directed=False)
    _u, lab_f = np.unique(lab[: len(f)], return_inverse=True)
    t = mesh.vertices[f] - mesh.vertices.mean(0)
    vol = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6.0
    return lab_f, np.bincount(lab_f, weights=vol)


def _winding(tri: np.ndarray, p: np.ndarray) -> float:
    """How many times the triangles (n, 3, 3) wind around point p: about 1 (or -1) inside a closed surface, 0 outside."""
    a, b, c = (tri[:, i] - p for i in range(3))
    la, lb, lc = (np.linalg.norm(q, axis=1) for q in (a, b, c))
    num = np.einsum("ij,ij->i", a, np.cross(b, c))
    den = la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la + np.einsum("ij,ij->i", c, a) * lb
    return float(np.arctan2(num, den).sum() / (2.0 * math.pi))


class _Surfaces:
    """Triangles of every separate surface with its bounding box, grouped once: bodies may have thousands of cavities."""

    def __init__(self, mesh: trimesh.Trimesh, lab: np.ndarray) -> None:
        self.order = np.argsort(lab, kind="stable")
        self.start = np.r_[0, np.cumsum(np.bincount(lab))]
        self.tri = mesh.vertices[mesh.faces]
        first = self.start[:-1]
        self.lo, self.hi = (op.reduceat(side(self.tri, axis=1)[self.order], first, axis=0) for op, side in ((np.minimum, np.min), (np.maximum, np.max)))
        self.affordable = int(max(200, 3e8 / max(len(mesh.faces), 1)))             # how many surfaces can be tested in about a minute

    def of(self, i: int) -> np.ndarray:
        return self.tri[self.order[self.start[i]: self.start[i + 1]]]

    def enclosed(self, i: int) -> bool:
        """Whether surface i lies inside another surface (then a negative volume is a cavity, not a part turned inside out)."""
        around = np.flatnonzero((self.lo <= self.lo[i]).all(1) & (self.hi >= self.hi[i]).all(1))
        p = self.of(i)[0].mean(0)
        return round(sum(abs(_winding(self.of(int(k)), p)) for k in around if k != i)) % 2 == 1


def overlap_share(mesh: trimesh.Trimesh) -> float:
    """Part of the solid volume that is counted more than once (overlapping parts, a surface crossing itself).

    Along vertical lines through the body the number of entered-but-not-left surfaces must be 0 or 1.
    """
    from biotopo.engine.final_check import _column_hits, _grid_for

    ext = np.maximum(np.asarray(mesh.extents, float), 1e-9)
    tri = mesh.vertices[mesh.faces][:, :, :2]
    shadow = float(np.prod(np.ptp(tri, axis=1), axis=1).sum())                   # all triangle boxes seen from above: bounds the work
    h = float(max(math.sqrt(ext[0] * ext[1] / 90_000.0), max(ext[0], ext[1]) / 3000.0, math.sqrt(shadow / 30_000_000.0)))
    lo, shape = _grid_for(mesh.bounds, h)
    col, z, up = _column_hits(mesh, h, lo, shape)
    if len(col) < 2:
        return 0.0
    count = np.cumsum(np.where(up, -1, 1))
    same = col[1:] == col[:-1]
    first = np.flatnonzero(np.r_[True, ~same])                                   # each column starts from zero, whatever happened in the one before
    count = count - np.repeat(np.r_[0, count[first[1:] - 1]], np.diff(np.r_[first, len(col)]))
    dz, inside = np.where(same, z[1:] - z[:-1], 0.0), np.abs(count[:-1])
    solid = float(dz[inside >= 1].sum())
    return float(dz[inside >= 2].sum()) / solid if solid > 0.0 else 0.0


def _volume_words(mm3: float) -> Tuple[str, str]:
    v = abs(mm3)
    en = f"{v * 1e-9:.3g} m³" if v >= 1e8 else f"{v * 1e-3:.4g} cm³"
    return pl_num(en), en


def examine(mesh: trimesh.Trimesh) -> Dict[str, Any]:
    """Facts about a mesh in mm: size, volume, closedness, pieces, cavities, overlap. Changes nothing."""
    open_e, turned, crowded = edge_defects(mesh.faces)
    sheets = flat_sheets(mesh)
    lab, vols = _pieces(mesh)
    total = float(vols.sum())
    sign = -1.0 if total < 0.0 else 1.0
    big = max(float(np.abs(vols).max()), 1e-12)
    solid_ids = [int(i) for i in np.argsort(-vols * sign) if vols[i] * sign > 1e-9 * big]
    holes = [int(i) for i in range(len(vols)) if vols[i] * sign < -1e-9 * big]
    closed = open_e == 0 and turned == 0 and sheets == 0
    tested = 0
    if closed and holes:
        surf = _Surfaces(mesh, lab)
        tested = min(len(holes), surf.affordable)
        flipped = [i for i in holes[:tested] if not surf.enclosed(i)]              # a separate part turned inside out is no cavity
        if flipped:
            turned, closed = int(np.isin(lab, flipped).sum()), False
    rows = []
    for i in solid_ids[:12]:
        pts = mesh.vertices[mesh.faces[lab == i].ravel()]
        rows.append({"volume_mm3": round(abs(float(vols[i])), 3), "min_mm": [round(float(v), 3) for v in pts.min(0)], "max_mm": [round(float(v), 3) for v in pts.max(0)]})
    return {
        "faces": int(len(mesh.faces)), "vertices": int(len(mesh.vertices)),
        "size_mm": [round(float(v), 3) for v in mesh.extents],
        "bounds_mm": [[round(float(v), 3) for v in b] for b in mesh.bounds],
        "volume_mm3": round(abs(total), 3), "closed": closed, "open_edges": open_e, "turned_edges": turned, "crowded_edges": crowded, "flat_sheets": sheets,
        "normals_inside_out": bool(closed and total < 0.0),
        "pieces": len(solid_ids) if closed else int(len(vols)), "cavities": len(holes) if closed else None, "cavities_untested": len(holes) - tested if closed else 0,
        "largest_pieces": rows if closed and len(solid_ids) > 1 else [],
        "overlap_pct": round(100.0 * overlap_share(mesh), 3) if closed else None,
    }


# ------------------------------------------------------------------------------------------- repairs (only on request)
def _repair(mesh: trimesh.Trimesh, names: Sequence[str]) -> Tuple[trimesh.Trimesh, List[Dict[str, Any]]]:
    ops: List[Dict[str, Any]] = []

    def record(op: str, pl: str, en: str, before: trimesh.Trimesh, after: trimesh.Trimesh) -> None:
        v0, v1 = abs(float(before.volume)), abs(float(after.volume))
        (p0, e0), (p1, e1) = _volume_words(v0), _volume_words(v1)
        ops.append({"op": op, "repair": True, "volume_before_mm3": round(v0, 3), "volume_after_mm3": round(v1, 3),
                    "faces_before": int(len(before.faces)), "faces_after": int(len(after.faces)),
                    "pl": f"{pl} Objętość {p0} → {p1}, trójkąty {len(before.faces)} → {len(after.faces)}.",
                    "en": f"{en} Volume {e0} → {e1}, triangles {len(before.faces)} → {len(after.faces)}."})

    if "fill_holes" in names:
        old = mesh.copy()
        trimesh.repair.fill_holes(mesh)
        record("fill_holes", "Naprawa na polecenie: zaklejono małe dziury w powierzchni.", "Repair on request: small holes in the surface were closed.", old, mesh)
    if "fix_normals" in names:
        old = mesh.copy()
        trimesh.repair.fix_normals(mesh, multibody=True)
        lab, vols = _pieces(mesh)
        outward = np.flatnonzero(vols > 0.0) if len(vols) > 1 else np.zeros(0, int)
        surf = _Surfaces(mesh, lab)
        if len(outward) > surf.affordable:
            raise BodyError(f"Nie naprawiam zwrotu trójkątów: bryła ma {len(outward)} osobnych powierzchni i nie sprawdzę, które są pustkami. Popraw to we własnym programie.",
                            f"The triangles are not turned: the body has {len(outward)} separate surfaces and it cannot be checked which are cavities. Fix it in your own program.")
        inner = [int(i) for i in outward if surf.enclosed(int(i))]                # the repair turns every surface outwards: turn cavities back
        back = np.isin(lab, inner)
        mesh.faces[back] = mesh.faces[back][:, ::-1]
        record("fix_normals", "Naprawa na polecenie: ujednolicono zwrot trójkątów.", "Repair on request: triangles were turned to face the same way.", old, mesh)
    if "union" in names:
        import manifold3d as mf

        old, solids, mid = mesh.copy(), [], mesh.bounds.mean(0)                   # near zero, because manifold3d keeps 32-bit coordinates
        lab, _vols = _pieces(mesh)
        for i in range(int(lab.max()) + 1):
            part = trimesh.Trimesh(vertices=mesh.vertices - mid, faces=mesh.faces[lab == i], process=False)
            part.remove_unreferenced_vertices()
            if edge_defects(part.faces)[0]:
                raise BodyError("Nie łączę części, bo któraś nie jest szczelna. Zamknij ją u siebie albo dodaj naprawę fill_holes.",
                                "The parts are not joined because one of them is open. Close it on your side or add the repair fill_holes.")
            m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(part.vertices, np.float32), tri_verts=np.asarray(part.faces, np.uint32)))
            if m.status() != mf.Error.NoError:
                raise BodyError("Nie udało się połączyć części: któraś nie jest poprawną bryłą. Połącz je we własnym programie.",
                                "The parts could not be joined: one of them is not a valid solid. Join them in your own program.")
            solids.append((float(m.volume()), m))
        plus = [m for v, m in solids if v > 0.0]
        minus = [m for v, m in solids if v < 0.0]                                # closed cavities keep their negative surface
        if minus:
            raise BodyError("Łączenie części z zamkniętymi pustkami nie jest obsługiwane. Połącz je we własnym programie.",
                            "Joining parts that contain closed cavities is not supported. Join them in your own program.")
        out = mf.Manifold.batch_boolean(plus, mf.OpType.Add).to_mesh()
        mesh = trimesh.Trimesh(vertices=np.asarray(out.vert_properties[:, :3], np.float64) + mid, faces=np.asarray(out.tri_verts, np.int64), process=False)
        record("union", f"Naprawa na polecenie: połączono {len(plus)} części w jedną bryłę (suma logiczna).", f"Repair on request: {len(plus)} parts were joined (boolean union).", old, mesh)
    return mesh, ops


# ------------------------------------------------------------------------------------------- public API
def file_transform(units: str, scale: float = 1.0, up_axis: str = "z") -> np.ndarray:
    """3 x 3 matrix from file coordinates to program coordinates (mm, Z up)."""
    if units not in UNITS_MM:
        raise BodyError(f"Podaj units: jedną z wartości {', '.join(UNITS_MM)}.", f"Give units: one of {', '.join(UNITS_MM)}.")
    if not (math.isfinite(scale) and 1e-6 <= scale <= 1e6):
        raise BodyError("scale musi być liczbą od 0,000001 do 1 000 000.", "scale must be a number from 0.000001 to 1,000,000.")
    if up_axis not in ("z", "y"):
        raise BodyError("up_axis może być 'z' albo 'y'.", "up_axis can be 'z' or 'y'.")
    turn = np.eye(3) if up_axis == "z" else np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])   # y up: (x, y, z) -> (x, -z, y)
    return turn * (UNITS_MM[units] * float(scale))


def facts_about(mesh: trimesh.Trimesh, units: str = "mm") -> Dict[str, Any]:
    """`examine` in words: the same facts with `problems` (it cannot be checked yet) and `notices`. The mesh is in mm."""
    problems: List[Dict[str, str]] = []
    notes: List[Dict[str, str]] = []

    def problem(code: str, pl: str, en: str) -> None:
        problems.append({"code": code, "pl": pl, "en": en})

    ext = float(np.max(mesh.extents))
    info = examine(mesh)
    size = " × ".join(f"{v:.4g}" for v in mesh.extents)
    if not info["closed"]:
        if info["open_edges"]:
            problem("not_closed", f"Powierzchnia nie jest szczelna: {info['open_edges']} otwartych krawędzi. Zamknij ją w programie, z którego pochodzi, albo wczytaj jeszcze raz z naprawą „zaklej małe dziury” (w API: repair = [\"fill_holes\"]).",
                    f"The surface is not closed: {info['open_edges']} open edges. Close it in the program it comes from, or import it again with the repair “close small holes” (in the API: repair = [\"fill_holes\"]).")
        elif info["flat_sheets"]:
            problem("no_thickness", f"W pliku jest płat bez grubości: {info['flat_sheets']} trójkątów leży plecami do siebie i nic między nimi nie ma. Nadaj mu grubość albo usuń go u siebie.",
                    f"The file has a sheet without thickness: {info['flat_sheets']} triangles lie back to back with nothing between them. Give it a thickness or remove it on your side.")
        else:
            problem("turned_triangles", f"Część trójkątów jest zwrócona w przeciwną stronę ({info['turned_edges']} krawędzi). Popraw to u siebie albo wczytaj jeszcze raz z naprawą „odwróć źle zwrócone trójkąty” (w API: repair = [\"fix_normals\"]).",
                    f"Some triangles face the wrong way ({info['turned_edges']} edges). Fix it on your side or import it again with the repair “turn wrong triangles” (in the API: repair = [\"fix_normals\"]).")
    else:
        if info["overlap_pct"] > 0.01:
            pct = f"{info['overlap_pct']:.3g}"
            problem("parts_overlap", f"Części zachodzą na siebie: {pl_num(pct)}% objętości liczy się podwójnie. Połącz je u siebie albo wczytaj jeszcze raz z naprawą „połącz zachodzące części” (w API: repair = [\"union\"]).",
                    f"Parts overlap: {pct}% of the volume is counted twice. Join them on your side or import it again with the repair “join overlapping parts” (in the API: repair = [\"union\"]).")
        if info["volume_mm3"] <= 0.0:
            problem("no_volume", "Bryła nie ma objętości.", "The body has no volume.")
        if info["pieces"] > 1:
            notes.append(notice("several_pieces",
                f"Bryła ma {info['pieces']} oddzielnych kawałków. Kontrola skleja te, które stykają się w siatce obliczeniowej, a resztę pomija i mówi, ile jej jest. Styków, śrub i cięgien nie liczy.",
                f"The body consists of {info['pieces']} separate pieces. The check glues those that touch in the analysis grid, leaves out the rest and says how much that is. It does not analyse joints, bolts or tendons."))
        if info["crowded_edges"]:
            notes.append(notice("touching_along_edges", f"W {info['crowded_edges']} krawędziach spotykają się więcej niż dwa trójkąty: części stykają się tam tylko linią, a linia niczego nie przenosi.",
                                f"More than two triangles meet at {info['crowded_edges']} edges: parts touch only along a line there, and a line carries nothing.", level="info"))
        if info["cavities"]:
            notes.append(notice("closed_cavities", f"W środku są zamknięte pustki ({info['cavities']}). Kontrola liczy je jako puste.",
                                f"There are closed cavities inside ({info['cavities']}). The check treats them as empty.", level="info"))
        if info["cavities_untested"]:
            notes.append(notice("cavities_untested", f"Pustek jest tak dużo, że położenia {info['cavities_untested']} z nich program nie sprawdził. Jeżeli to osobne części zwrócone na lewą stronę, wynik będzie zły.",
                                f"There are so many cavities that the position of {info['cavities_untested']} of them was not checked. If they are separate parts turned inside out, the result will be wrong."))
        if info["normals_inside_out"]:
            notes.append(notice("inside_out", "Trójkąty są zwrócone do środka. Wyniku to nie zmienia, ale inne programy mogą źle pokazać bryłę.",
                                "The triangles face inwards. The result does not depend on it, but other programs may show the body wrongly.", level="info"))
    if ext < 5.0 or ext > 200_000.0:
        notes.append(notice("odd_size", f"Bryła ma {pl_num(size)} mm. Sprawdź, czy jednostki ({units}) i skala są właściwe.",
                            f"The body measures {size} mm. Check that the units ({units}) and the scale are right."))
    info.update(problems=problems, notices=notes)
    return info


def load_body(
    data: bytes, file_name: str, units: str, scale: float = 1.0, up_axis: str = "z", repair: Sequence[str] = (),
    expected_size: Optional[Sequence[float]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Mesh in mm (Z up) and the report described in the module docstring. `expected_size`: size along x, y, z in file units."""
    fmt = Path(str(file_name)).suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        raise BodyError(f"Nieobsługiwany format „{fmt or '?'}”. Przyjmuję: {', '.join(FORMATS)}.", f"Unsupported format “{fmt or '?'}”. Accepted: {', '.join(FORMATS)}.")
    unknown = [r for r in repair if r not in REPAIRS]
    if unknown:
        raise BodyError(f"Nieznana naprawa: {', '.join(map(str, unknown))}. Dostępne: {', '.join(REPAIRS)}.", f"Unknown repair: {', '.join(map(str, unknown))}. Available: {', '.join(REPAIRS)}.")
    m3 = file_transform(units, scale, up_axis)
    mesh, declared = _parse(data, fmt)
    ops: List[Dict[str, Any]] = []
    notes: List[Dict[str, str]] = []
    problems: List[Dict[str, str]] = []

    def problem(code: str, pl: str, en: str) -> None:
        problems.append({"code": code, "pl": pl, "en": en})

    raw_ext = np.asarray(mesh.extents, float)
    if expected_size is not None:
        want = np.asarray(expected_size, float)
        if want.shape != (3,) or not np.isfinite(want).all() or (want <= 0).any():
            raise BodyError("expected_size to trzy dodatnie liczby [x, y, z] w jednostkach pliku.", "expected_size is three positive numbers [x, y, z] in the units of the file.")
        if (np.abs(raw_ext - want) > 0.02 * want).any():
            got, exp = (" × ".join(f"{v:.4g}" for v in q) for q in (raw_ext, want))
            problem("size_differs", f"Bryła w pliku ma {pl_num(got)} {units}, a zapowiedziano {pl_num(exp)} {units}. Sprawdź jednostki i skalę.",
                    f"The body in the file measures {got} {units}, announced: {exp} {units}. Check the units and the scale.")
    if declared is not None and abs(declared - UNITS_MM[units]) > 1e-9:
        name = next((k for k, v in _UNIT_NAMES.items() if v == declared), "?")
        problem("units_differ", f"Plik 3MF podaje jednostkę „{name}”, a w żądaniu jest {units}. Ustal, która jest prawdziwa.",
                f"The 3MF file declares the unit “{name}”, while the request says {units}. Decide which one is right.")
    if fmt == "glb" and up_axis == "z":
        notes.append(notice("glb_axis", "Format GLB zwykle ma oś Y do góry. Przyjęto Z do góry, jak w żądaniu; jeśli bryła leży na boku, podaj up_axis = y.",
                            "GLB files usually have Y up. Z up was used, as requested; if the body lies on its side, give up_axis = y.", level="info"))
    if not np.array_equal(m3, np.eye(3)):
        turned = " i obrócono bryłę tak, że oś Y pliku jest teraz osią Z" if up_axis == "y" else ""
        ops.append({"op": "to_program_units", "repair": False, "factor": UNITS_MM[units] * scale, "up_axis": up_axis,
                    "pl": f"Przeliczono współrzędne na milimetry (× {pl_num(f'{UNITS_MM[units] * scale:g}')}){turned}.",
                    "en": f"Coordinates converted to millimetres (× {UNITS_MM[units] * scale:g})" + (" and the body turned so that Y of the file is now Z." if up_axis == "y" else ".")})
    mesh.vertices = mesh.vertices @ m3.T
    ext = float(np.max(mesh.extents))
    if not (0.0 < ext <= MAX_EXTENT_MM):
        raise BodyError(f"Bryła ma {ext / 1000.0:.4g} m. To poza zakresem programu, sprawdź jednostki.", f"The body measures {ext / 1000.0:.4g} m. This is out of range, check the units.")
    n0 = len(mesh.vertices)
    uniq, inv = np.unique(mesh.vertices, axis=0, return_inverse=True)              # exactly equal only: a tolerance could weld two surfaces
    if len(uniq) != n0:
        mesh = trimesh.Trimesh(vertices=uniq, faces=inv.reshape(-1)[mesh.faces], process=False)
    if len(mesh.vertices) != n0:
        ops.append({"op": "merge_equal_vertices", "repair": False, "before": n0, "after": int(len(mesh.vertices)),
                    "pl": f"Sklejono wierzchołki o tych samych współrzędnych ({n0} → {len(mesh.vertices)}). Kształt się nie zmienił.",
                    "en": f"Vertices with equal coordinates were merged ({n0} → {len(mesh.vertices)}). The shape did not change."})
    if repair:
        mesh, done = _repair(mesh, repair)
        ops += done
        notes += [notice(f"repair_{o['op']}", o["pl"], o["en"]) for o in done]
    info = facts_about(mesh, units)
    problems += info.pop("problems")
    notes += info.pop("notices")
    info.update(file_name=Path(str(file_name)).name, format=fmt, units=units, scale=float(scale), up_axis=up_axis, file_bytes=len(data),
                body_id=body_id(mesh), operations=ops, problems=problems, notices=notes, checkable=not problems)
    return mesh, info


def measure(data: bytes, file_name: str) -> Dict[str, Any]:
    """{size: along x, y, z in the units of the file, triangles, units: what the file says itself (3MF) or None}."""
    fmt = Path(str(file_name)).suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        raise BodyError(f"Nieobsługiwany format „{fmt or '?'}”. Przyjmuję: {', '.join(FORMATS)}.", f"Unsupported format “{fmt or '?'}”. Accepted: {', '.join(FORMATS)}.")
    mesh, declared = _parse(data, fmt)
    return {"size": [float(v) for v in mesh.extents], "triangles": int(len(mesh.faces)), "units": next((k for k, v in UNITS_MM.items() if declared is not None and abs(v - declared) < 1e-9), None)}


def split_solids(mesh: trimesh.Trimesh) -> List[trimesh.Trimesh]:
    """Closed surfaces of a mesh one by one, also when neighbours touch with whole faces (precast elements in place).

    Where two solids touch, an edge belongs to four triangles. Around such an edge a triangle goes with the next one across
    its own material, not with the neighbour's.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    f, v = np.asarray(mesh.faces, dtype=np.int64), np.asarray(mesh.vertices, dtype=np.float64)
    e = f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    face = np.repeat(np.arange(len(f)), 3)
    key = e.min(1) * (int(f.max()) + 1) + e.max(1)
    order = np.argsort(key, kind="stable")
    first = np.flatnonzero(np.r_[True, np.diff(key[order]) != 0])
    count = np.diff(np.r_[first, len(order)])
    two = first[count == 2]
    a, b = [face[order[two]]], [face[order[two + 1]]]
    for s, n in zip(first[count > 2], count[count > 2]):
        rows = order[s: s + n]
        p, q = v[e[rows[0]].min()], v[e[rows[0]].max()]
        axis = (q - p) / max(float(np.linalg.norm(q - p)), 1e-30)
        third = f[face[rows]].sum(1) - e[rows].sum(1)                                  # the corner away from the edge
        out = v[third] - p
        out -= np.outer(out @ axis, axis)
        x = out[0] / max(float(np.linalg.norm(out[0])), 1e-30)
        turn = np.round(np.arctan2(out @ np.cross(axis, x), out @ x), 7) % round(2.0 * math.pi, 7)
        opens = e[rows, 0] > e[rows, 1]                                                # material on the side of growing angle
        ring = sorted(range(n), key=lambda i: (turn[i], opens[i]))                     # at one angle: first the face that ends a solid, then the one that starts the next
        for k, i in enumerate(ring):
            j = ring[(k + 1) % n]
            if opens[i] and not opens[j]:
                a.append(face[rows[i: i + 1]])
                b.append(face[rows[j: j + 1]])
    a, b = np.concatenate(a), np.concatenate(b)
    n, lab = connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(len(f), len(f))), directed=False)
    parts = []
    for faces in np.split(np.argsort(lab, kind="stable"), np.cumsum(np.bincount(lab))[:-1]):
        used, own = np.unique(f[faces], return_inverse=True)
        parts.append(trimesh.Trimesh(vertices=v[used], faces=own.reshape(-1, 3), process=False))
    return parts


def explode_moves(boxes: np.ndarray) -> np.ndarray:
    """Default moves (n, 3) of elements with bounding boxes (n, 2, 3): apart along the longest axis of the whole; elements
    that share a stretch of this axis (layers, two sides) also move apart across it, up / down and sideways."""
    lo, hi = boxes[:, 0].min(0), boxes[:, 1].max(0)
    size = np.maximum(hi - lo, 1e-9)
    a = int(np.argmax(size))
    mid = boxes.mean(1)
    move = np.zeros_like(mid)
    move[:, a] = 0.35 * (mid[:, a] - 0.5 * (lo[a] + hi[a]))
    length = np.maximum(boxes[:, 1, a] - boxes[:, 0, a], 1e-9)
    for i in range(len(boxes)):
        shared = np.minimum(boxes[:, 1, a], boxes[i, 1, a]) - np.maximum(boxes[:, 0, a], boxes[i, 0, a])
        beside = np.flatnonzero(shared > 0.25 * np.minimum(length, length[i]))
        for b in (k for k in range(3) if k != a):
            d = mid[i, b] - mid[beside, b].mean()
            if abs(d) > 0.08 * size[b]:
                move[i, b] = math.copysign(0.55 * size[b], d)
    return move


DISPLAY_FACES = 700_000                                # above this the screen gets a lighter copy; the check never does


def display_mesh(mesh: trimesh.Trimesh) -> Tuple[trimesh.Trimesh, Optional[Dict[str, str]]]:
    """Copy for the screen and a notice when it is simplified."""
    if len(mesh.faces) <= DISPLAY_FACES:
        return mesh, None
    from biotopo.engine.preview_renderer import _decimate_vertex_cluster

    light = mesh
    for cells in (520, 420, 340, 270, 210):
        v, f, _c = _decimate_vertex_cluster(np.asarray(mesh.vertices), np.asarray(mesh.faces), None, float(np.max(mesh.extents)) / cells)
        light = trimesh.Trimesh(vertices=v, faces=f, process=False)
        if len(light.faces) <= DISPLAY_FACES:
            break
    return light, notice(
        "display_simplified", f"Ekran pokazuje uproszczoną siatkę ({len(light.faces)} zamiast {len(mesh.faces)} trójkątów), żeby widok był płynny. Kontrola liczy oryginał.",
        f"The screen shows a simplified mesh ({len(light.faces)} instead of {len(mesh.faces)} triangles) to stay smooth. The check uses the original.", level="info")


def colour_mesh(mesh: trimesh.Trimesh, max_faces: int = 260_000) -> trimesh.Trimesh:
    """Same surface with triangles small enough to carry a colour field (a plain box has only 8 vertices)."""
    v, f = np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces)
    want = float(np.max(mesh.extents)) / 90.0
    for _ in range(9):
        edge = np.linalg.norm(v[f] - v[f[:, [1, 2, 0]]], axis=2).max(1)
        if 4 * len(f) > max_faces or float(edge.max()) <= want:
            break
        v, f = trimesh.remesh.subdivide(v, f, face_index=np.flatnonzero(edge > want))
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def body_id(mesh: trimesh.Trimesh) -> str:
    """Fingerprint of the geometry the program works on (vertices in mm and faces)."""
    d = hashlib.sha256(np.ascontiguousarray(mesh.vertices, np.float64).tobytes())
    d.update(np.ascontiguousarray(mesh.faces, np.int64).tobytes())
    return d.hexdigest()


def save_body(mesh: trimesh.Trimesh, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f"{body_id(mesh)}.npz"
    try:
        open_body(dst.stem, folder)
    except BodyError:                                                             # missing or damaged: write it (again)
        tmp = dst.with_name(f".{uuid.uuid4().hex}.tmp.npz")
        try:
            np.savez_compressed(tmp, vertices=np.asarray(mesh.vertices, np.float64), faces=np.asarray(mesh.faces, np.int64))
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
    return dst


def open_body(ident: str, folder: Path) -> trimesh.Trimesh:
    """Stored body by its fingerprint; the content is verified against it."""
    if not (len(ident) == 64 and all(c in "0123456789abcdef" for c in ident)):
        raise BodyError("Niepoprawny identyfikator bryły.", "Invalid body identifier.")
    src = folder / f"{ident}.npz"
    if not src.is_file():
        raise BodyError("Nie ma już pliku tej bryły. Wczytaj ją jeszcze raz.", "The file of this body is gone. Import it again.")
    damaged = BodyError("Zapisana bryła jest uszkodzona. Wczytaj ją jeszcze raz.", "The stored body is damaged. Import it again.")
    try:
        with np.load(src, allow_pickle=False) as d:
            mesh = trimesh.Trimesh(vertices=d["vertices"], faces=d["faces"], process=False)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise damaged from exc
    if body_id(mesh) != ident:
        raise damaged
    return mesh
