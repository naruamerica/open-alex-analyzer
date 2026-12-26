"""SQLite-backed TTL response cache for API requests."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def make_cache_key(endpoint: str, params: dict[str, Any]) -> str:
    """Create a deterministic SHA-256 cache key excluding sensitive credentials."""
    clean_params = {
        k: v
        for k, v in sorted(params.items())
        if k.lower() not in ("api_key", "mailto") and v is not None and v != ""
    }
    raw = json.dumps({"endpoint": endpoint, "params": clean_params}, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SQLiteCache:
    """Persistent TTL cache stored in the `api_cache` table."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH, default_ttl_hours: int = 24):
        self.db_path = db_path
        self.default_ttl_hours = max(1, int(default_ttl_hours))

    def get(self, endpoint: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        key = make_cache_key(endpoint, params)
        now_iso = _utc_now().isoformat()
        with db_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT response_json, expires_at
                FROM api_cache
                WHERE cache_key = ?
                """,
                (key,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] <= now_iso:
                conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (key,))
                return None
            try:
                return json.loads(row["response_json"])
            except json.JSONDecodeError:
                return None

    def set(
        self,
        endpoint: str,
        params: dict[str, Any],
        response_data: dict[str, Any],
        http_status: int = 200,
        ttl_hours: Optional[int] = None,
    ) -> None:
        key = make_cache_key(endpoint, params)
        now = _utc_now()
        hours = self.default_ttl_hours if ttl_hours is None else max(1, int(ttl_hours))
        expires = now + timedelta(hours=hours)
        clean_params = {
            k: v
            for k, v in sorted(params.items())
            if k.lower() not in ("api_key", "mailto")
        }
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO api_cache (
                    cache_key, endpoint, params_json, response_json,
                    http_status, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    response_json = excluded.response_json,
                    http_status = excluded.http_status,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    key,
                    endpoint,
                    json.dumps(clean_params, ensure_ascii=False, sort_keys=True),
                    json.dumps(response_data, ensure_ascii=False),
                    http_status,
                    now.isoformat(),
                    expires.isoformat(),
                ),
            )

    def purge_expired(self) -> int:
        now_iso = _utc_now().isoformat()
        with db_session(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM api_cache WHERE expires_at <= ?", (now_iso,)
            )
            return cur.rowcount

    def clear_all(self) -> int:
        with db_session(self.db_path) as conn:
            cur = conn.execute("DELETE FROM api_cache")
            return cur.rowcount

    def stats(self) -> dict[str, Any]:
        now_iso = _utc_now().isoformat()
        with db_session(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM api_cache").fetchone()[0]
            active = conn.execute(
                "SELECT COUNT(*) FROM api_cache WHERE expires_at > ?", (now_iso,)
            ).fetchone()[0]
            rows = conn.execute(
                """
                SELECT cache_key, endpoint, params_json, http_status, created_at, expires_at
                FROM api_cache
                ORDER BY created_at DESC
                LIMIT 100
                """
            ).fetchall()
            return {
                "total": total,
                "active": active,
                "expired": max(0, total - active),
                "entries": [dict(r) for r in rows],
            }
