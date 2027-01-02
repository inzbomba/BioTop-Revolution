"""The project format in a form an agent can read at once: one line for a field, rare parts only by name.

The full JSON Schema has over 60 thousand characters, more than many clients pass on to the model at all. `short()` keeps what is needed to write
a project; `part(name)` gives the full schema of one piece of it.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from biotopo.models import BionicSpec

EVERYDAY = ("FunctionalZone", "OrganicStroke", "BionicParameters", "LoadSettings", "PlannedForce", "SurfaceLoad", "LoadCase", "OptimizerSettings")      # what an ordinary project is written with
ABOUT = 95                                                             # characters of a description that stay


def _full() -> Dict[str, Any]:
    return BionicSpec.model_json_schema()


def _kind(p: Dict[str, Any]) -> str:
    """The type of a field in a few characters."""
    if "$ref" in p:
        return p["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in p:
        return " | ".join(dict.fromkeys(_kind(q) for q in p["anyOf"] if q.get("type") != "null"))
    if "allOf" in p and len(p["allOf"]) == 1:
        return _kind(p["allOf"][0])
    if "enum" in p:
        return " | ".join(map(str, p["enum"]))
    if "const" in p:
        return str(p["const"])
    if p.get("type") == "array":
        many = p.get("prefixItems")
        if many:
            return "[" + ", ".join(_kind(q) for q in many) + "]"
        inner = _kind(p.get("items") or {})
        size = p.get("minItems") if p.get("minItems") == p.get("maxItems") else None
        return f"[{inner} x{size}]" if size else f"[{inner}, …]"
    return {"string": "text", "boolean": "true/false", "object": "{…}", "integer": "int"}.get(str(p.get("type")), str(p.get("type") or "any"))


def _limits(p: Dict[str, Any]) -> str:
    for q in (p, *(p.get("anyOf") or [])):
        lo, hi = q.get("minimum", q.get("exclusiveMinimum")), q.get("maximum", q.get("exclusiveMaximum"))
        if lo is not None or hi is not None:
            return f" {'' if lo is None else format(lo, 'g')}..{'' if hi is None else format(hi, 'g')}"
    return ""


def _line(p: Dict[str, Any], required: bool) -> str:
    out = _kind(p) + _limits(p)
    if required:
        out += ", required"
    elif p.get("default") not in (None, "", [], {}) and not isinstance(p.get("default"), (list, dict)):
        out += f", default {str(p['default']).lower() if isinstance(p['default'], bool) else p['default']}"
    said = " ".join(str(p.get("description") or "").split())
    if said and "enum" not in p:                                       # the values say it already; the whole text is in the full part
        out += ": " + (said if len(said) <= ABOUT else said[: said.rfind(" ", 0, ABOUT)].rstrip(",;:.(") + "…")
    return out


def _fields(model: Dict[str, Any]) -> Dict[str, str]:
    must = set(model.get("required") or [])
    return {k: _line(p, k in must) for k, p in (model.get("properties") or {}).items()}


def short() -> Dict[str, Any]:
    """{"project": fields, "FunctionalZone": fields, …, "more": names of the rarer parts}."""
    full = _full()
    defs = full.get("$defs") or {}
    return {"project": _fields(full), **{k: _fields(defs[k]) for k in EVERYDAY if k in defs}, "more": [k for k in defs if k not in EVERYDAY]}


def names() -> List[str]:
    full = _full()
    return ["project", *full["$defs"], *full["properties"]]


def part(name: str) -> Optional[Dict[str, Any]]:
    """The full JSON Schema of one piece: a type (`OrganicStroke`) or a field of the project (`strokes`). None when there is no such piece."""
    full = _full()
    defs = full["$defs"]
    wanted = str(name).strip()
    if wanted == "project":
        return {"properties": full["properties"], "required": full.get("required") or []}
    hit = next((k for k in defs if k.lower() == wanted.lower()), None)
    if hit is None and wanted in full["properties"]:
        text = str(full["properties"][wanted])
        hit = next((k for k in sorted(defs, key=len, reverse=True) if f"#/$defs/{k}'" in text), None)
        if hit is None:
            return full["properties"][wanted]
    return None if hit is None else {"type_name": hit, **defs[hit]}
