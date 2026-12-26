"""Application settings management (environment variables + local config file)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
EXPORTS_DIR = DATA_DIR / "exports"
DEFAULT_DB_PATH = DATA_DIR / "rip.db"
LOCAL_CONFIG_PATH = DATA_DIR / "local_config.json"

# Load .env if present in project root
load_dotenv(PROJECT_ROOT / ".env")


@dataclass
class AppSettings:
    openalex_api_key: str = ""
    openalex_mailto: str = ""
    cache_ttl_hours: int = 24
    default_max_records: int = 200
    language: str = "ja"

    @property
    def has_api_key(self) -> bool:
        return bool(self.openalex_api_key.strip())

    def masked_api_key(self) -> str:
        key = self.openalex_api_key.strip()
        if not key:
            return ""
        if len(key) <= 8:
            return "*" * len(key)
        return f"{key[:4]}{'*' * (len(key) - 8)}{key[-4:]}"


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


def _read_local_config(config_path: Path = LOCAL_CONFIG_PATH) -> dict:
    if not config_path.exists():
        return {}
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _read_streamlit_secret(name: str) -> str:
    """Safely read a key from Streamlit Cloud `st.secrets` if available."""
    try:
        import streamlit as st

        val = st.secrets.get(name, "")
        return str(val).strip() if val is not None else ""
    except Exception:
        return ""


def load_settings(config_path: Path = LOCAL_CONFIG_PATH) -> AppSettings:
    """Load settings with precedence: env vars > Streamlit secrets > local_config.json > defaults."""
    local = _read_local_config(config_path)

    env_api_key = os.getenv("OPENALEX_API_KEY", "").strip() or _read_streamlit_secret("OPENALEX_API_KEY")
    env_mailto = os.getenv("OPENALEX_MAILTO", "").strip() or _read_streamlit_secret("OPENALEX_MAILTO")
    env_ttl = os.getenv("RIP_CACHE_TTL_HOURS", "").strip() or _read_streamlit_secret("RIP_CACHE_TTL_HOURS")

    api_key = env_api_key or str(local.get("openalex_api_key", "")).strip()
    mailto = env_mailto or str(local.get("openalex_mailto", "")).strip()

    ttl = local.get("cache_ttl_hours", 24)
    if env_ttl.isdigit():
        ttl = int(env_ttl)
    try:
        ttl = max(1, int(ttl))
    except (TypeError, ValueError):
        ttl = 24

    try:
        max_records = max(10, int(local.get("default_max_records", 200)))
    except (TypeError, ValueError):
        max_records = 200

    language = str(local.get("language", "ja"))
    if language not in ("ja", "en"):
        language = "ja"

    return AppSettings(
        openalex_api_key=api_key,
        openalex_mailto=mailto,
        cache_ttl_hours=ttl,
        default_max_records=max_records,
        language=language,
    )


def save_settings(settings: AppSettings, config_path: Path = LOCAL_CONFIG_PATH) -> None:
    """Persist settings to local_config.json (gitignored)."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(settings)
    config_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def env_key_source() -> Optional[str]:
    """Return 'env' if OPENALEX_API_KEY is set in environment, else None."""
    if os.getenv("OPENALEX_API_KEY", "").strip():
        return "env"
    return None
