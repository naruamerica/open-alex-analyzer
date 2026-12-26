"""Repository layer for safe upserts and queries on the SQLite database."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def utc_today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class ResearchRepository:
    """Central data-access class. Uses UPSERT to avoid duplicates and never deletes on error."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path

    def upsert_parsed_works(self, parsed_bundle: list[dict[str, Any]]) -> dict[str, int]:
        """Atomically upsert normalized works and all related entities."""
        now = utc_now_iso()
        today = utc_today_str()
        counts = {
            "works": 0,
            "sources": 0,
            "topics": 0,
            "authors": 0,
            "institutions": 0,
            "citations": 0,
        }
        if not parsed_bundle:
            return counts

        with db_session(self.db_path) as conn:
            for item in parsed_bundle:
                # 1. Source
                source = item.get("source")
                if source and source.get("id"):
                    conn.execute(
                        """
                        INSERT INTO sources (
                            id, display_name, issn_l, issn_json, type,
                            host_organization_name, is_oa, works_count, cited_by_count,
                            fetched_at, updated_at, raw_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            display_name = COALESCE(excluded.display_name, sources.display_name),
                            issn_l = COALESCE(excluded.issn_l, sources.issn_l),
                            issn_json = COALESCE(excluded.issn_json, sources.issn_json),
                            type = COALESCE(excluded.type, sources.type),
                            host_organization_name = COALESCE(excluded.host_organization_name, sources.host_organization_name),
                            is_oa = COALESCE(excluded.is_oa, sources.is_oa),
                            updated_at = excluded.updated_at
                        """,
                        (
                            source["id"],
                            source.get("display_name") or "Unknown Source",
                            source.get("issn_l"),
                            json.dumps(source.get("issn") or [], ensure_ascii=False),
                            source.get("type"),
                            source.get("host_organization_name"),
                            1 if source.get("is_oa") else (0 if source.get("is_oa") is False else None),
                            source.get("works_count"),
                            source.get("cited_by_count"),
                            now,
                            now,
                            json.dumps(source, ensure_ascii=False),
                        ),
                    )
                    counts["sources"] += 1

                # 2. Topics
                for topic in item.get("topics", []):
                    if not topic.get("id"):
                        continue
                    conn.execute(
                        """
                        INSERT INTO topics (
                            id, display_name, subfield_id, subfield_name,
                            field_id, field_name, domain_id, domain_name, fetched_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            display_name = excluded.display_name,
                            subfield_id = COALESCE(excluded.subfield_id, topics.subfield_id),
                            subfield_name = COALESCE(excluded.subfield_name, topics.subfield_name),
                            field_id = COALESCE(excluded.field_id, topics.field_id),
                            field_name = COALESCE(excluded.field_name, topics.field_name),
                            domain_id = COALESCE(excluded.domain_id, topics.domain_id),
                            domain_name = COALESCE(excluded.domain_name, topics.domain_name),
                            fetched_at = excluded.fetched_at
                        """,
                        (
                            topic["id"],
                            topic.get("display_name") or "Unknown Topic",
                            topic.get("subfield_id"),
                            topic.get("subfield_name"),
                            topic.get("field_id"),
                            topic.get("field_name"),
                            topic.get("domain_id"),
                            topic.get("domain_name"),
                            now,
                        ),
                    )
                    counts["topics"] += 1

                # 3. Work
                w = item["work"]
                conn.execute(
                    """
                    INSERT INTO works (
                        id, doi, title, publication_year, publication_date, type,
                        cited_by_count, fwci, citation_normalized_percentile,
                        is_in_top_1_percent, is_in_top_10_percent,
                        is_oa, oa_status, oa_url,
                        primary_source_id, primary_topic_id,
                        abstract_text, language,
                        counts_by_year_json, keywords_json,
                        data_source, fetched_at, updated_at, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        doi = COALESCE(excluded.doi, works.doi),
                        title = COALESCE(excluded.title, works.title),
                        publication_year = COALESCE(excluded.publication_year, works.publication_year),
                        publication_date = COALESCE(excluded.publication_date, works.publication_date),
                        type = COALESCE(excluded.type, works.type),
                        cited_by_count = excluded.cited_by_count,
                        fwci = excluded.fwci,
                        citation_normalized_percentile = excluded.citation_normalized_percentile,
                        is_in_top_1_percent = excluded.is_in_top_1_percent,
                        is_in_top_10_percent = excluded.is_in_top_10_percent,
                        is_oa = excluded.is_oa,
                        oa_status = excluded.oa_status,
                        oa_url = excluded.oa_url,
                        primary_source_id = COALESCE(excluded.primary_source_id, works.primary_source_id),
                        primary_topic_id = COALESCE(excluded.primary_topic_id, works.primary_topic_id),
                        abstract_text = COALESCE(excluded.abstract_text, works.abstract_text),
                        language = COALESCE(excluded.language, works.language),
                        counts_by_year_json = excluded.counts_by_year_json,
                        keywords_json = excluded.keywords_json,
                        updated_at = excluded.updated_at,
                        raw_json = excluded.raw_json
                    """,
                    (
                        w["id"],
                        w.get("doi"),
                        w.get("title"),
                        w.get("publication_year"),
                        w.get("publication_date"),
                        w.get("type"),
                        w.get("cited_by_count", 0),
                        w.get("fwci"),
                        w.get("citation_normalized_percentile"),
                        w.get("is_in_top_1_percent"),
                        w.get("is_in_top_10_percent"),
                        w.get("is_oa"),
                        w.get("oa_status"),
                        w.get("oa_url"),
                        w.get("primary_source_id"),
                        w.get("primary_topic_id"),
                        w.get("abstract_text"),
                        w.get("language"),
                        json.dumps(w.get("counts_by_year") or [], ensure_ascii=False),
                        json.dumps(w.get("keywords") or [], ensure_ascii=False),
                        w.get("data_source", "openalex"),
                        now,
                        now,
                        json.dumps(w.get("raw") or {}, ensure_ascii=False),
                    ),
                )
                counts["works"] += 1

                # 4. Citation snapshot (daily longitudinal tracking)
                conn.execute(
                    """
                    INSERT INTO citation_snapshots (work_id, snapshot_date, cited_by_count, fwci)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(work_id, snapshot_date) DO UPDATE SET
                        cited_by_count = excluded.cited_by_count,
                        fwci = excluded.fwci
                    """,
                    (w["id"], today, w.get("cited_by_count", 0), w.get("fwci")),
                )

                # 5. Work-Topics links
                for wt in item.get("work_topics", []):
                    conn.execute(
                        """
                        INSERT INTO work_topics (work_id, topic_id, score, is_primary)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(work_id, topic_id) DO UPDATE SET
                            score = excluded.score,
                            is_primary = excluded.is_primary
                        """,
                        (w["id"], wt["topic_id"], wt.get("score"), 1 if wt.get("is_primary") else 0),
                    )

                # 6. Authors, Institutions, Countries, Authorships
                for auth in item.get("authorships", []):
                    author_id = auth.get("author_id")
                    if not author_id:
                        continue
                    conn.execute(
                        """
                        INSERT INTO authors (
                            id, display_name, orcid, fetched_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            display_name = COALESCE(excluded.display_name, authors.display_name),
                            orcid = COALESCE(excluded.orcid, authors.orcid),
                            updated_at = excluded.updated_at
                        """,
                        (
                            author_id,
                            auth.get("author_name") or "Unknown Author",
                            auth.get("orcid"),
                            now,
                            now,
                        ),
                    )
                    counts["authors"] += 1

                    inst_ids = []
                    for inst in auth.get("institutions", []):
                        inst_id = inst.get("id")
                        if not inst_id:
                            continue
                        inst_ids.append(inst_id)
                        cc = inst.get("country_code")
                        if cc:
                            conn.execute(
                                "INSERT OR IGNORE INTO countries (country_code) VALUES (?)",
                                (cc,),
                            )
                        conn.execute(
                            """
                            INSERT INTO institutions (
                                id, display_name, ror, country_code, type, fetched_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(id) DO UPDATE SET
                                display_name = COALESCE(excluded.display_name, institutions.display_name),
                                ror = COALESCE(excluded.ror, institutions.ror),
                                country_code = COALESCE(excluded.country_code, institutions.country_code),
                                type = COALESCE(excluded.type, institutions.type),
                                updated_at = excluded.updated_at
                            """,
                            (
                                inst_id,
                                inst.get("display_name") or "Unknown Institution",
                                inst.get("ror"),
                                cc,
                                inst.get("type"),
                                now,
                                now,
                            ),
                        )
                        counts["institutions"] += 1
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO work_institutions (
                                work_id, author_id, institution_id, country_code
                            ) VALUES (?, ?, ?, ?)
                            """,
                            (w["id"], author_id, inst_id, cc),
                        )

                    for cc in auth.get("countries", []):
                        if cc:
                            conn.execute(
                                "INSERT OR IGNORE INTO countries (country_code) VALUES (?)",
                                (cc,),
                            )

                    conn.execute(
                        """
                        INSERT INTO work_authorships (
                            work_id, author_id, author_order, author_position,
                            is_corresponding, raw_affiliation,
                            institution_ids_json, country_codes_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(work_id, author_id, author_order) DO UPDATE SET
                            author_position = excluded.author_position,
                            is_corresponding = excluded.is_corresponding,
                            raw_affiliation = excluded.raw_affiliation,
                            institution_ids_json = excluded.institution_ids_json,
                            country_codes_json = excluded.country_codes_json
                        """,
                        (
                            w["id"],
                            author_id,
                            auth.get("author_order", 0),
                            auth.get("author_position"),
                            1 if auth.get("is_corresponding") else 0,
                            auth.get("raw_affiliation"),
                            json.dumps(inst_ids, ensure_ascii=False),
                            json.dumps(auth.get("countries") or [], ensure_ascii=False),
                        ),
                    )

                # 7. Citations (referenced_works)
                for cited_id in item.get("referenced_works", []):
                    if not cited_id:
                        continue
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO citations (
                            citing_work_id, cited_work_id, citing_source_id, fetched_at
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (w["id"], cited_id, w.get("primary_source_id"), now),
                    )
                    counts["citations"] += 1

        return counts

    def clear_works_data(self) -> int:
        """
        Clear stored works and derived entity rows while preserving registries,
        search history, acquisition logs, and API cache.
        Called ONLY after a new fetch succeeds or on explicit user reset.
        """
        with db_session(self.db_path) as conn:
            deleted = conn.execute("SELECT COUNT(*) FROM works").fetchone()[0]
            conn.execute("DELETE FROM citations")
            conn.execute("DELETE FROM work_authorships")
            conn.execute("DELETE FROM work_institutions")
            conn.execute("DELETE FROM work_topics")
            conn.execute("DELETE FROM citation_snapshots")
            conn.execute("DELETE FROM works")
            conn.execute("DELETE FROM authors")
            conn.execute("DELETE FROM institutions")
            conn.execute("DELETE FROM topics")
            conn.execute("DELETE FROM sources")
            return int(deleted)

    def delete_unregistered_works(self) -> int:
        """Delete works whose primary_source_id is not in journal_registry."""
        with db_session(self.db_path) as conn:
            cur = conn.execute(
                """
                DELETE FROM works
                WHERE primary_source_id IS NULL
                   OR primary_source_id NOT IN (SELECT source_id FROM journal_registry)
                """
            )
            deleted = cur.rowcount
            # Clean up orphaned citations & sources not referenced by any remaining work
            conn.execute(
                "DELETE FROM citations WHERE citing_work_id NOT IN (SELECT id FROM works)"
            )
            conn.execute(
                """
                DELETE FROM sources
                WHERE id NOT IN (SELECT DISTINCT primary_source_id FROM works WHERE primary_source_id IS NOT NULL)
                  AND id NOT IN (SELECT source_id FROM journal_registry)
                """
            )
            return int(deleted)

    def log_search_history(
        self,
        query_label: str,
        query_params: dict[str, Any],
        total_hits: int,
        fetched_count: int,
        status: str,
        error_message: Optional[str] = None,
        data_source: str = "openalex",
    ) -> int:
        with db_session(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO search_history (
                    query_label, data_source, query_params_json,
                    total_hits, fetched_count, status, error_message, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    query_label,
                    data_source,
                    json.dumps(query_params, ensure_ascii=False),
                    total_hits,
                    fetched_count,
                    status,
                    error_message,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def log_acquisition(
        self,
        endpoint: str,
        query_params: dict[str, Any],
        status: str,
        http_status: Optional[int],
        fetched_count: int,
        started_at: str,
        credits_used: Optional[int] = None,
        error_message: Optional[str] = None,
        data_source: str = "openalex",
    ) -> int:
        with db_session(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO data_acquisition_logs (
                    data_source, endpoint, query_params_json, status, http_status,
                    fetched_count, credits_used, error_message, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data_source,
                    endpoint,
                    json.dumps(query_params, ensure_ascii=False),
                    status,
                    http_status,
                    fetched_count,
                    credits_used,
                    error_message,
                    started_at,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def register_keyword(
        self,
        keyword: str,
        category: Optional[str] = None,
        filter_params: Optional[dict[str, Any]] = None,
        alert_enabled: bool = False,
    ) -> None:
        now = utc_now_iso()
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO keyword_registry (
                    keyword, category, filter_params_json, alert_enabled, last_checked_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(keyword) DO UPDATE SET
                    category = COALESCE(excluded.category, keyword_registry.category),
                    filter_params_json = COALESCE(excluded.filter_params_json, keyword_registry.filter_params_json),
                    last_checked_at = excluded.last_checked_at
                """,
                (
                    keyword.strip(),
                    category,
                    json.dumps(filter_params or {}, ensure_ascii=False),
                    1 if alert_enabled else 0,
                    now,
                    now,
                ),
            )

    def register_journal(
        self,
        source_id: str,
        display_name: str,
        issn_l: Optional[str] = None,
        role: str = "watch",
        group_name: Optional[str] = None,
        notes: Optional[str] = None,
        preserve_role: bool = False,
    ) -> None:
        role_update = "journal_registry.role" if preserve_role else "excluded.role"
        with db_session(self.db_path) as conn:
            conn.execute(
                f"""
                INSERT INTO journal_registry (
                    source_id, display_name, issn_l, role, group_name, notes, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    issn_l = COALESCE(excluded.issn_l, journal_registry.issn_l),
                    role = {role_update},
                    group_name = COALESCE(excluded.group_name, journal_registry.group_name),
                    notes = COALESCE(excluded.notes, journal_registry.notes)
                """,
                (source_id, display_name, issn_l, role, group_name, notes, utc_now_iso()),
            )

    def seed_default_journals_if_empty(self) -> None:
        """Seed the core Internal Medicine peer group on fresh cloud deployments if registry is empty."""
        with db_session(self.db_path) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM journal_registry").fetchone()[0]
            if cnt > 0:
                return
        defaults = [
            ("https://openalex.org/S154471048", "Internal Medicine", "0918-2918", "own", "Internal Medicine Peer Group", "Japan (JSIM)"),
            ("https://openalex.org/S60716783", "Internal Medicine Journal", "1444-0903", "competitor", "Internal Medicine Peer Group", "Australia (Wiley)"),
            ("https://openalex.org/S2764791449", "Journal of General and Family Medicine", "2189-6577", "competitor", "Internal Medicine Peer Group", "Japan (Wiley)"),
            ("https://openalex.org/S162267923", "The Korean Journal of Internal Medicine", "1226-3303", "competitor", "Internal Medicine Peer Group", "South Korea (KJIM)"),
        ]
        for sid, name, issn, role, grp, note in defaults:
            self.register_journal(sid, name, issn, role=role, group_name=grp, notes=note, preserve_role=True)

    def get_dashboard_summary(self) -> dict[str, Any]:
        with db_session(self.db_path) as conn:
            works_count = conn.execute("SELECT COUNT(*) FROM works").fetchone()[0]
            authors_count = conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
            institutions_count = conn.execute("SELECT COUNT(*) FROM institutions").fetchone()[0]
            sources_count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
            topics_count = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
            registered_journals = conn.execute("SELECT COUNT(*) FROM journal_registry").fetchone()[0]
            registered_keywords = conn.execute("SELECT COUNT(*) FROM keyword_registry").fetchone()[0]
            latest_fetch = conn.execute(
                "SELECT MAX(updated_at) FROM works"
            ).fetchone()[0]

            works_by_year = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT publication_year, COUNT(*) AS work_count,
                           SUM(cited_by_count) AS total_citations
                    FROM works
                    WHERE publication_year IS NOT NULL
                    GROUP BY publication_year
                    ORDER BY publication_year ASC
                    """
                ).fetchall()
            ]

            top_cited = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT w.id, w.title, w.publication_year, w.cited_by_count,
                           w.fwci, w.is_oa, w.doi, s.display_name AS source_name,
                           w.updated_at
                    FROM works w
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    ORDER BY w.cited_by_count DESC
                    LIMIT 10
                    """
                ).fetchall()
            ]

            top_topics = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT t.display_name AS topic_name, t.field_name,
                           COUNT(wt.work_id) AS work_count
                    FROM work_topics wt
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE wt.is_primary = 1
                    GROUP BY t.id
                    ORDER BY work_count DESC
                    LIMIT 10
                    """
                ).fetchall()
            ]

            recent_logs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, data_source, endpoint, status, http_status,
                           fetched_count, credits_used, error_message, finished_at
                    FROM data_acquisition_logs
                    ORDER BY id DESC
                    LIMIT 10
                    """
                ).fetchall()
            ]

            return {
                "works_count": works_count,
                "authors_count": authors_count,
                "institutions_count": institutions_count,
                "sources_count": sources_count,
                "topics_count": topics_count,
                "registered_journals": registered_journals,
                "registered_keywords": registered_keywords,
                "latest_fetch": latest_fetch,
                "works_by_year": works_by_year,
                "top_cited": top_cited,
                "top_topics": top_topics,
                "recent_logs": recent_logs,
            }

    def get_search_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, query_label, data_source, query_params_json,
                       total_hits, fetched_count, status, error_message, executed_at
                FROM search_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_acquisition_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, data_source, endpoint, query_params_json, status,
                       http_status, fetched_count, credits_used, error_message,
                       started_at, finished_at
                FROM data_acquisition_logs
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def query_works_raw(
        self,
        keyword: Optional[str] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        work_type: Optional[str] = None,
        oa_only: bool = False,
        limit: int = 50000,
    ) -> list[dict[str, Any]]:
        """Return parsed raw_json objects for full-column bibliographic export."""
        clauses = ["1=1"]
        params: list[Any] = []
        if keyword:
            clauses.append("(w.title LIKE ? OR w.abstract_text LIKE ?)")
            like_val = f"%{keyword}%"
            params.extend([like_val, like_val])
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(year_start)
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(year_end)
        if work_type:
            clauses.append("w.type = ?")
            params.append(work_type)
        if oa_only:
            clauses.append("w.is_oa = 1")

        sql = f"""
            SELECT w.raw_json
            FROM works w
            WHERE {' AND '.join(clauses)}
            ORDER BY w.cited_by_count DESC, w.publication_year DESC
            LIMIT ?
        """
        params.append(limit)
        out: list[dict[str, Any]] = []
        with db_session(self.db_path) as conn:
            for row in conn.execute(sql, params).fetchall():
                if row["raw_json"]:
                    try:
                        out.append(json.loads(row["raw_json"]))
                    except json.JSONDecodeError:
                        continue
        return out

    def query_works(
        self,
        keyword: Optional[str] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        work_type: Optional[str] = None,
        oa_only: bool = False,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if keyword:
            clauses.append("(w.title LIKE ? OR w.abstract_text LIKE ?)")
            like_val = f"%{keyword}%"
            params.extend([like_val, like_val])
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(year_start)
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(year_end)
        if work_type:
            clauses.append("w.type = ?")
            params.append(work_type)
        if oa_only:
            clauses.append("w.is_oa = 1")

        sql = f"""
            SELECT w.id, w.doi, w.title, w.publication_year, w.publication_date,
                   w.type, w.cited_by_count, w.fwci, w.citation_normalized_percentile,
                   w.is_oa, w.oa_status, w.oa_url, w.language,
                   s.display_name AS journal_name, s.issn_l,
                   t.display_name AS primary_topic, t.field_name,
                   w.fetched_at, w.updated_at
            FROM works w
            LEFT JOIN sources s ON w.primary_source_id = s.id
            LEFT JOIN topics t ON w.primary_topic_id = t.id
            WHERE {' AND '.join(clauses)}
            ORDER BY w.cited_by_count DESC, w.publication_year DESC
            LIMIT ?
        """
        params.append(limit)
        with db_session(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
