"""One sentence of the program in both languages, for the places that have always passed plain Polish text on.

`Both` is that Polish text (every old reader still gets a `str`) and carries its English twin in `.en`. `pairs` turns a list of them
into [{pl, en}] for the screen and for files, where the twin would otherwise be lost.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List

_LABELS = Path(__file__).resolve().parent / "web" / "static" / "js" / "labels.js"


class Both(str):
    """Polish text with its English twin."""

    en: str

    def __new__(cls, pl: str, en: str) -> "Both":
        out = super().__new__(cls, pl)
        out.en = en
        return out

    def __getnewargs__(self) -> tuple:                                         # copies and pickles keep the twin
        return str(self), self.en


def en_of(text: Any) -> str:
    """The English twin; a text that has none is given as it is."""
    return getattr(text, "en", None) or str(text)


def pairs(texts: Iterable[Any]) -> List[Dict[str, str]]:
    return [{"pl": str(t), "en": en_of(t)} for t in texts]


@lru_cache(maxsize=1)
def _labels() -> Dict[str, str]:
    text = r"'((?:[^'\\]|\\.)*)'"
    found = re.findall(rf"\[{text}, {text}\]", _LABELS.read_text(encoding="utf-8")) if _LABELS.is_file() else []
    return {pl.replace("\\'", "'"): en.replace("\\'", "'") for pl, en in found}


def english_name(name: str) -> str:
    """The English name of a material, filling or reinforcement: the same words as on the screen (labels.js)."""
    return _labels().get(name) or _labels().get(re.sub(r"^\W+", "", name)) or name
