"""Words and numbers under the four-view preview.

Every number of a checked body comes from the same check as the verdict. Without a check the numbers of the quick
calculation are there, and the line says that they are an estimate: its stress may be many times too low.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from biotopo.notices import pl_num

VIEWS = {"pl": ("Izometria 3D", "Przód (XZ)", "Bok (YZ)", "Góra (XY)"), "en": ("Isometric 3D", "Front (XZ)", "Side (YZ)", "Top (XY)")}
_W = {
    "pl": {"project": "Projekt", "size": "Wymiary", "faces": "Trójkąty", "parts": "Części", "closed": "Siatka zamknięta", "yes": "tak", "no": "nie", "body": "Gotowa bryła", "sf": "zapas", "stress": "naprężenie", "wall": "ścianka",
           "volume": "objętość", "mass": "masa", "real": " (rzeczywisty obiekt)", "ground": "styk z podłożem", "guess": "Szacunek", "unchecked": "Wytrzymałości nie sprawdzono", "coarse": "Zapasu jeszcze nie znamy, sprawdź gotową bryłę", "sketch": "Szkic, bryły jeszcze nie ma", "stage1": "Szkic, etap 1",
           "scale": "Naprężenie: niskie → wysokie", "grid": "Siatka {step} mm | A podpora (zielone) | L obciążenie i siła (czerwone) | K wykluczenie albo otwór (niebieskie) | HS największe naprężenie (do 3 miejsc)"},
    "en": {"project": "Project", "size": "Size", "faces": "Triangles", "parts": "Parts", "closed": "Closed mesh", "yes": "yes", "no": "no", "body": "Finished body", "sf": "safety factor", "stress": "stress", "wall": "wall",
           "volume": "volume", "mass": "mass", "real": " (real object)", "ground": "contact with the ground", "guess": "Estimate", "unchecked": "Strength not checked", "coarse": "Safety factor not known yet, check the finished body", "sketch": "Sketch, there is no body yet", "stage1": "Sketch, stage 1",
           "scale": "Stress: low → high", "grid": "Grid {step} mm | A support (green) | L load and force (red) | K keep-out or opening (blue) | HS highest stress (up to 3 places)"},
}


def clean_lang(lang: Any) -> str:
    return "en" if str(lang or "").lower().startswith("en") else "pl"


def word(key: str, lang: str = "pl") -> str:
    return _W[clean_lang(lang)][key]


def _positive(*values: Any) -> Optional[float]:
    for v in values:
        try:
            if float(v) > 0.0:
                return float(v)
        except (TypeError, ValueError):
            continue
    return None


def _mass(grams: float) -> str:
    if grams >= 1e7:
        return f"{float(f'{grams / 1e6:.3g}'):g} t"
    return f"{float(f'{grams / 1000.0:.3g}'):g} kg" if grams >= 1000.0 else f"{float(f'{grams:.3g}'):g} g"


def _numbers(w: Dict[str, str], stress: Optional[float], wall: Optional[float], volume: Optional[float], grams: Optional[float]) -> str:
    """Only what is known; nothing is shown as a dash or a question mark."""
    rows = [(w["stress"], None if stress is None else f"{float(f'{stress:.3g}'):g} MPa"), (w["wall"], None if wall is None else f"{float(f'{wall:.3g}'):g} mm"),
            (w["volume"], None if volume is None else f"{float(f'{volume:.4g}'):g} cm³"), (w["mass"], None if grams is None else _mass(grams))]
    return ", ".join(f"{k} {v}" for k, v in rows if v)


def footer(meta: Optional[Dict[str, Any]], faces: int = 0, size_mm: Optional[Sequence[float]] = None, lang: str = "pl") -> Dict[str, str]:
    """{about, strength}: the part of the first line after the name of the project, and the second line."""
    lang = clean_lang(lang)
    w, m = _W[lang], meta or {}
    fc = m.get("final_check") if isinstance(m.get("final_check"), dict) else {}
    verdict = fc.get("verdict") if isinstance(fc.get("verdict"), dict) else {}
    checked = bool(verdict) and verdict.get("status") != "error" and fc.get("sf_p98") is not None

    about = [f"{w['size']}: " + " × ".join(f"{float(v):.1f}" for v in size_mm) + " mm"] if size_mm is not None else []
    about.append(f"{w['faces']}: {int(m.get('faces') or faces)}")
    if m.get("connected_components") is not None:
        about.append(f"{w['parts']}: {m['connected_components']}")
    closed = next((v for v in (m.get("is_watertight"), fc.get("stl_watertight")) if isinstance(v, bool)), None)
    if closed is not None:
        about.append(f"{w['closed']}: {w['yes' if closed else 'no']}")

    if checked:
        scale = float((fc.get("scale") or {}).get("model_scale") or 1.0)
        real = _positive(fc.get("real_mass_kg")) if scale > 1.0 else None       # the other sizes are those of the model
        known = _numbers(w, _positive(fc.get("vm_max_excl_mpa"), fc.get("vm_p98_mpa")), _positive(fc.get("thinnest_member_mm"), float(fc.get("elements_per_wall") or 0.0) * float(fc.get("h_mm") or 0.0)), _positive((fc.get("exact") or {}).get("volume_cm3")),
                         _positive(None if real is None else 1000.0 * real, fc.get("voxel_mass_g"))) + ("" if real is None else w["real"])
        strength = f"{w['body']}: {verdict.get('label_en' if lang == 'en' else 'label_pl')} ({w['sf']} {float(fc['sf_p98']):.3g}) | {known}"
    else:
        solid = _positive(m.get("volume_cm3"), 1e-3 * float(m.get("sdf_solid_volume_mm3") or 0.0))
        known = _numbers(w, _positive(m.get("max_von_mises_mpa")), _positive(m.get("measured_min_wall_mm")), solid, _positive(m.get("selected_mass_g"), 1e3 * float(m.get("self_weight_mass_kg") or 0.0)))
        sf = _positive(m.get("safety_factor"))
        head = (w["sketch"] if m.get("safety_factor") == "Stage1" else w["unchecked"] if int(m.get("faces") or 0) > 0 and not fc else
                w["coarse"] if sf is None or fc or (m.get("coarse_sf_unreliable") and m.get("sf_source") != "final_body") else "")
        known = ", ".join(q for q in (f"{w['sf']} {sf:.3g}" if sf is not None and not head else "", known) if q)
        strength = " | ".join(q for q in (head, f"{w['guess']}: {known}" if known else "") if q)
    if int(m.get("ground_contact_count") or 0) > 0 and _positive(m.get("ground_contact_area_cm2")):
        strength += f" | {w['ground']} {float(m['ground_contact_area_cm2']):.4g} cm²"
    if lang == "pl":
        about, strength = [pl_num(a) for a in about], pl_num(strength)
    return {"about": " | ".join(about), "strength": strength}
