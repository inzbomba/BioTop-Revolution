"""How alive a new body is when nobody says it: five settings that follow the imagination. The same numbers are in web/static/atlas/js/alive.js.

Measured on 29 December 2026 on three bodies (chair of trees v7, chair with a trunk drawn at full imagination, bracket). The bracket grows from its supports and forces: with the values
below its form stays and its weakest place has a margin of 13.8 (lively) and 15.5 (bold) in place of 10.0. Freedom beyond the outline is the exception: at any value it wrapped the bracket in a cage
of branches, twice as wide, so by itself it is zero and only the user gives it. The two chairs are drawn with bars and plates: there the same settings made lumps on the feet, spikes and a torn seat,
and the drawn chair fell from "holds" to "undecided". So a drawn body keeps zero everywhere.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Tuple

from biotopo.models import BionicSpec

AT = (0.0, 0.3, 0.7, 1.0)                                            # imagination: calm up to 0.30, bold from 0.71
AUTO: Dict[str, Tuple[float, float, float, float]] = {
    "stress_streamline_ribs": (0.0, 0.0, 0.35, 0.6), "bionic_fenestration": (0.0, 0.0, 0.25, 0.45), "spatial_freedom": (0.0, 0.0, 0.0, 0.0),
    "multiscale_hierarchy": (0.0, 0.0, 0.25, 0.5), "mattheck_bio_fillet": (0.0, 0.2, 0.4, 0.7),
}


def value(key: str, flair: float) -> float:
    f, v = min(1.0, max(0.0, float(flair))), AUTO[key]
    i = max(1, next(k for k, x in enumerate(AT) if f <= x))
    return round(v[i - 1] + (v[i] - v[i - 1]) * (f - AT[i - 1]) / (AT[i] - AT[i - 1]), 2)


def drawn(spec: BionicSpec) -> bool:
    """A body made of bars and plates that somebody drew; the others grow between their supports and forces."""
    parts = [s for s in spec.strokes if s.kind != "cutout"]
    return spec.external_body is not None or len(parts) >= 3 or any(s.kind in ("shell", "wall", "plate", "ring") for s in parts)


def follow_flair(spec: BionicSpec, chosen: Iterable[Any] = ()) -> BionicSpec:
    """The five settings by the imagination of this project; those `chosen` by the user stay as they are."""
    keep = {str(k).split(".")[-1] for k in chosen}
    s = spec.model_copy(deep=True)
    for key in AUTO:
        if key not in keep:
            setattr(s.bionic, key, 0.0 if drawn(s) else value(key, s.bionic.bionic_flair))
    return s
