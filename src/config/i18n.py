"""Simple JSON-based internationalization helper (Japanese / English)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent / "locales"


@lru_cache(maxsize=4)
def _load_locale(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    if not path.exists():
        path = LOCALES_DIR / "ja.json"
    return json.loads(path.read_text(encoding="utf-8"))


def t(key: str, lang: str = "ja", **kwargs) -> str:
    """Translate a key into the requested language with optional format args."""
    catalog = _load_locale(lang)
    text = catalog.get(key)
    if text is None:
        text = _load_locale("en").get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError):
            return text
    return text
