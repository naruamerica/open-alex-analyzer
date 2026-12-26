"""Phase 3 Journal Intelligence: Analysis, Benchmarking, Topic Positioning, and Citation Flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session


class JournalAnalyzer:
    """Journal-level bibliometric & competitive intelligence strictly on SQLite data."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path

    def list_available_journals(self, search_text: str = "") -> pd.DataFrame:
        """List journals present in stored works, joined with journal_registry metadata."""
        params: list[Any] = []
        where_extra = ""
        if search_text.strip():
            q = f"%{search_text.strip()}%"
            where_extra = "AND (s.display_name LIKE ? OR s.issn_l LIKE ? OR s.id LIKE ?)"
            params.extend([q, q, q])

        sql = f"""
            SELECT s.id AS source_id,
                   s.display_name AS journal_name,
                   s.issn_l,
                   s.type AS source_type,
                   s.host_organization_name,
                   jr.role AS registry_role,
                   jr.group_name,
                   COUNT(w.id) AS stored_works,
                   SUM(w.cited_by_count) AS total_citations,
                   MIN(w.publication_year) AS min_year,
                   MAX(w.publication_year) AS max_year
            FROM sources s
            JOIN works w ON w.primary_source_id = s.id
            LEFT JOIN journal_registry jr ON jr.source_id = s.id
            WHERE 1=1 {where_extra}
            GROUP BY s.id
            ORDER BY stored_works DESC, total_citations DESC
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        return pd.DataFrame(rows)

    def list_registered_journals(self) -> pd.DataFrame:
        with db_session(self.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT jr.source_id, jr.display_name, jr.issn_l, jr.role,
                           jr.group_name, jr.notes, jr.added_at,
                           COUNT(w.id) AS stored_works
                    FROM journal_registry jr
                    LEFT JOIN works w ON w.primary_source_id = jr.source_id
                    GROUP BY jr.source_id
                    ORDER BY jr.role ASC, stored_works DESC
                    """
                ).fetchall()
            ]
        return pd.DataFrame(rows)

    def remove_registered_journal(self, source_id: str) -> None:
        with db_session(self.db_path) as conn:
            conn.execute("DELETE FROM journal_registry WHERE source_id = ?", (source_id,))

    def list_fields_for_journals(self, source_ids: list[str]) -> list[str]:
        if not source_ids:
            return []
        ph = ",".join("?" for _ in source_ids)
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                f"""
                SELECT DISTINCT t.field_name
                FROM works w
                JOIN topics t ON w.primary_topic_id = t.id
                WHERE w.primary_source_id IN ({ph}) AND t.field_name IS NOT NULL
                ORDER BY t.field_name
                """,
                source_ids,
            ).fetchall()
        return [r[0] for r in rows]

    # ------------------------------------------------------------------
    # 4-2. Journal Analysis (Single Journal Deep-Dive)
    # ------------------------------------------------------------------
    def analyze_journal(
        self,
        source_id: str,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
    ) -> dict[str, Any]:
        clauses = ["w.primary_source_id = ?"]
        params: list[Any] = [source_id]
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(int(year_end))
        where_sql = " AND ".join(clauses)

        with db_session(self.db_path) as conn:
            src_row = conn.execute(
                "SELECT id, display_name, issn_l, type, host_organization_name, is_oa FROM sources WHERE id = ?",
                (source_id,),
            ).fetchone()
            if not src_row:
                return {}

            works_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id, w.title, w.doi, w.publication_year, w.type,
                           w.cited_by_count, w.fwci, w.citation_normalized_percentile,
                           w.is_in_top_1_percent, w.is_in_top_10_percent,
                           w.is_oa, w.oa_status, w.updated_at,
                           t.display_name AS primary_topic, t.field_name
                    FROM works w
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    ORDER BY w.cited_by_count DESC, w.publication_year DESC
                    """,
                    params,
                ).fetchall()
            ]

            if not works_rows:
                return {"source": dict(src_row), "works": pd.DataFrame()}

            work_ids = [r["id"] for r in works_rows]
            ph = ",".join("?" for _ in work_ids)

            # Countries per work (for international co-authorship rate & country breakdown)
            country_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT work_id, country_code
                    FROM work_institutions
                    WHERE work_id IN ({ph}) AND country_code IS NOT NULL
                    """,
                    work_ids,
                ).fetchall()
            ]

            inst_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id AS institution_id, i.display_name AS institution_name,
                           i.country_code, COUNT(DISTINCT wi.work_id) AS works_count
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    WHERE wi.work_id IN ({ph})
                    GROUP BY i.id
                    ORDER BY works_count DESC
                    LIMIT 30
                    """,
                    work_ids,
                ).fetchall()
            ]

            topic_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT t.id AS topic_id, t.display_name AS topic_name,
                           t.field_name, COUNT(DISTINCT wt.work_id) AS works_count
                    FROM work_topics wt
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE wt.work_id IN ({ph}) AND wt.is_primary = 1
                    GROUP BY t.id
                    ORDER BY works_count DESC
                    LIMIT 25
                    """,
                    work_ids,
                ).fetchall()
            ]

        works_df = pd.DataFrame(works_rows)
        n_works = len(works_df)
        total_cites = int(works_df["cited_by_count"].fillna(0).sum())
        avg_cites = round(total_cites / n_works, 2) if n_works else 0.0
        med_cites = round(float(works_df["cited_by_count"].fillna(0).median()), 2) if n_works else 0.0
        avg_fwci = round(float(works_df["fwci"].dropna().mean()), 2) if works_df["fwci"].notna().any() else None
        oa_count = int((works_df["is_oa"] == 1).sum())
        oa_rate = round(100.0 * oa_count / n_works, 1) if n_works else 0.0

        # International co-authorship: works with >= 2 distinct countries
        c_df = pd.DataFrame(country_rows)
        if not c_df.empty:
            countries_by_work = (
                c_df.groupby("work_id")["country_code"]
                .apply(lambda s: sorted(set(s.dropna().tolist())))
            )
            intl_map = {wid: cs for wid, cs in countries_by_work.items() if len(cs) >= 2}
            intl_works = len(intl_map)
            intl_works_df = works_df[works_df["id"].isin(intl_map.keys())].copy()
            if not intl_works_df.empty:
                intl_works_df["countries"] = intl_works_df["id"].map(
                    lambda wid: ", ".join(intl_map.get(wid, []))
                )
                intl_works_df["country_count"] = intl_works_df["id"].map(
                    lambda wid: len(intl_map.get(wid, []))
                )
            country_counts = (
                c_df.groupby("country_code", as_index=False)["work_id"]
                .nunique()
                .rename(columns={"work_id": "works_count"})
                .sort_values("works_count", ascending=False)
            )
        else:
            intl_works = 0
            intl_works_df = pd.DataFrame()
            country_counts = pd.DataFrame(columns=["country_code", "works_count"])

        intl_rate = round(100.0 * intl_works / n_works, 1) if n_works else 0.0

        yearly = (
            works_df.dropna(subset=["publication_year"])
            .groupby("publication_year", as_index=False)
            .agg(
                works_count=("id", "count"),
                total_citations=("cited_by_count", "sum"),
                avg_citations=("cited_by_count", "mean"),
                oa_rate=("is_oa", lambda s: round(100.0 * (s == 1).mean(), 1)),
            )
            .sort_values("publication_year")
        )
        yearly["avg_citations"] = yearly["avg_citations"].round(2)

        by_type = (
            works_df.assign(work_type=works_df["type"].fillna("unknown"))
            .groupby("work_type", as_index=False)["id"]
            .count()
            .rename(columns={"id": "works_count"})
            .sort_values("works_count", ascending=False)
        )

        by_oa = (
            works_df.assign(oa_label=works_df["oa_status"].fillna("unknown"))
            .groupby("oa_label", as_index=False)["id"]
            .count()
            .rename(columns={"id": "works_count"})
            .sort_values("works_count", ascending=False)
        )

        return {
            "source": dict(src_row),
            "works_count": n_works,
            "total_citations": total_cites,
            "avg_citations": avg_cites,
            "median_citations": med_cites,
            "avg_fwci": avg_fwci,
            "oa_rate": oa_rate,
            "intl_collab_works": intl_works,
            "intl_collab_rate": intl_rate,
            "intl_works_df": intl_works_df,
            "works": works_df,
            "yearly": yearly,
            "by_type": by_type,
            "by_oa": by_oa,
            "topics": pd.DataFrame(topic_rows),
            "countries": country_counts,
            "institutions": pd.DataFrame(inst_rows),
        }

    # ------------------------------------------------------------------
    # 4-3. Journal Benchmarking (Multi-Journal Cohort-Aware Comparison)
    # ------------------------------------------------------------------
    def benchmark_journals(
        self,
        source_ids: list[str],
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        field_name: Optional[str] = None,
    ) -> dict[str, Any]:
        if not source_ids:
            return {"summary": pd.DataFrame(), "yearly": pd.DataFrame()}

        ph = ",".join("?" for _ in source_ids)
        clauses = [f"w.primary_source_id IN ({ph})"]
        params: list[Any] = list(source_ids)

        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(int(year_end))
        if field_name:
            clauses.append("t.field_name = ?")
            params.append(field_name)

        where_sql = " AND ".join(clauses)
        with db_session(self.db_path) as conn:
            works_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id, w.primary_source_id AS source_id,
                           s.display_name AS journal_name,
                           w.publication_year, w.cited_by_count, w.fwci,
                           w.is_in_top_10_percent, w.is_oa,
                           t.display_name AS primary_topic, t.field_name
                    FROM works w
                    JOIN sources s ON w.primary_source_id = s.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    """,
                    params,
                ).fetchall()
            ]
            if not works_rows:
                return {"summary": pd.DataFrame(), "yearly": pd.DataFrame()}

            work_ids = [r["id"] for r in works_rows]
            wph = ",".join("?" for _ in work_ids)
            country_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT wi.work_id, wi.country_code, w.primary_source_id AS source_id
                    FROM work_institutions wi
                    JOIN works w ON wi.work_id = w.id
                    WHERE wi.work_id IN ({wph}) AND wi.country_code IS NOT NULL
                    """,
                    work_ids,
                ).fetchall()
            ]
            inst_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.primary_source_id AS source_id, s.display_name AS journal_name,
                           i.display_name AS institution_name, i.country_code,
                           COUNT(DISTINCT wi.work_id) AS works_count
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    JOIN works w ON wi.work_id = w.id
                    JOIN sources s ON w.primary_source_id = s.id
                    WHERE wi.work_id IN ({wph})
                    GROUP BY w.primary_source_id, i.id
                    ORDER BY works_count DESC
                    """,
                    work_ids,
                ).fetchall()
            ]

        df = pd.DataFrame(works_rows)
        c_df = pd.DataFrame(country_rows)

        intl_work_set: set[str] = set()
        if not c_df.empty:
            c_per_work = c_df.groupby("work_id")["country_code"].nunique()
            intl_work_set = set(c_per_work[c_per_work >= 2].index.tolist())
        df["is_intl"] = df["id"].isin(intl_work_set).astype(int)

        summary_rows = []
        for (sid, jname), grp in df.groupby(["source_id", "journal_name"]):
            n = len(grp)
            fwci_s = grp["fwci"].dropna()
            summary_rows.append(
                {
                    "source_id": sid,
                    "journal_name": jname,
                    "works_count": n,
                    "total_citations": int(grp["cited_by_count"].fillna(0).sum()),
                    "avg_citations": round(float(grp["cited_by_count"].fillna(0).mean()), 2),
                    "median_citations": round(float(grp["cited_by_count"].fillna(0).median()), 2),
                    "avg_openalex_fwci": round(float(fwci_s.mean()), 2) if not fwci_s.empty else None,
                    "top_10_pct_rate": round(100.0 * (grp["is_in_top_10_percent"] == 1).mean(), 1),
                    "oa_rate": round(100.0 * (grp["is_oa"] == 1).mean(), 1),
                    "intl_collab_rate": round(100.0 * grp["is_intl"].mean(), 1),
                }
            )
        summary_df = pd.DataFrame(summary_rows).sort_values("avg_openalex_fwci", ascending=False, na_position="last")

        yearly_df = (
            df.dropna(subset=["publication_year"])
            .groupby(["publication_year", "journal_name"], as_index=False)
            .agg(
                works_count=("id", "count"),
                total_citations=("cited_by_count", "sum"),
                avg_citations=("cited_by_count", "mean"),
            )
            .sort_values("publication_year")
        )
        yearly_df["avg_citations"] = yearly_df["avg_citations"].round(2)

        country_mix = pd.DataFrame()
        if not c_df.empty:
            name_map = df[["source_id", "journal_name"]].drop_duplicates().set_index("source_id")["journal_name"].to_dict()
            c_df["journal_name"] = c_df["source_id"].map(name_map)
            country_mix = (
                c_df.groupby(["journal_name", "country_code"], as_index=False)["work_id"]
                .nunique()
                .rename(columns={"work_id": "works_count"})
                .sort_values(["journal_name", "works_count"], ascending=[True, False])
            )

        return {
            "summary": summary_df.reset_index(drop=True),
            "yearly": yearly_df,
            "country_mix": country_mix,
            "top_institutions": pd.DataFrame(inst_rows),
        }

    # ------------------------------------------------------------------
    # 4-4. Journal Topic Positioning
    # ------------------------------------------------------------------
    def get_topic_positioning(
        self,
        source_ids: list[str],
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        top_n_topics: int = 20,
    ) -> dict[str, Any]:
        if not source_ids:
            return {"matrix_pct": pd.DataFrame()}

        ph = ",".join("?" for _ in source_ids)
        clauses = [f"w.primary_source_id IN ({ph})", "wt.is_primary = 1"]
        params: list[Any] = list(source_ids)
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(int(year_end))

        with db_session(self.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT s.display_name AS journal_name,
                           w.publication_year,
                           t.display_name AS topic_name,
                           t.field_name,
                           COUNT(DISTINCT w.id) AS works_count
                    FROM works w
                    JOIN sources s ON w.primary_source_id = s.id
                    JOIN work_topics wt ON wt.work_id = w.id
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE {' AND '.join(clauses)}
                    GROUP BY s.id, w.publication_year, t.id
                    """,
                    params,
                ).fetchall()
            ]

        if not rows:
            return {"matrix_pct": pd.DataFrame(), "matrix_counts": pd.DataFrame()}

        df = pd.DataFrame(rows)
        jt = df.groupby(["journal_name", "topic_name"], as_index=False)["works_count"].sum()

        # Total per journal for percentage share
        j_totals = jt.groupby("journal_name")["works_count"].transform("sum")
        jt["share_pct"] = (100.0 * jt["works_count"] / j_totals).round(2)

        # Select top N topics overall
        top_topics = (
            jt.groupby("topic_name")["works_count"]
            .sum()
            .nlargest(top_n_topics)
            .index.tolist()
        )
        jt_top = jt[jt["topic_name"].isin(top_topics)]

        matrix_counts = jt_top.pivot_table(
            index="topic_name", columns="journal_name", values="works_count", fill_value=0
        )
        matrix_pct = jt_top.pivot_table(
            index="topic_name", columns="journal_name", values="share_pct", fill_value=0.0
        )

        # Shared vs. Unique topics across selected journals
        journal_presence = jt.groupby("topic_name")["journal_name"].agg(list).reset_index()
        journal_presence["journal_count"] = journal_presence["journal_name"].apply(len)
        total_counts = jt.groupby("topic_name")["works_count"].sum().to_dict()
        journal_presence["total_works"] = journal_presence["topic_name"].map(total_counts)
        journal_presence["journals"] = journal_presence["journal_name"].apply(lambda x: ", ".join(sorted(x)))

        shared_topics = (
            journal_presence[journal_presence["journal_count"] >= 2][
                ["topic_name", "journal_count", "total_works", "journals"]
            ]
            .sort_values(["journal_count", "total_works"], ascending=[False, False])
            .reset_index(drop=True)
        )
        unique_topics = (
            journal_presence[journal_presence["journal_count"] == 1][
                ["topic_name", "journals", "total_works"]
            ]
            .rename(columns={"journals": "journal_name"})
            .sort_values("total_works", ascending=False)
            .reset_index(drop=True)
        )

        yearly_topics = (
            df[df["topic_name"].isin(top_topics[:10])]
            .dropna(subset=["publication_year"])
            .groupby(["publication_year", "journal_name", "topic_name"], as_index=False)["works_count"]
            .sum()
            .sort_values("publication_year")
        )

        return {
            "long_df": jt_top,
            "matrix_counts": matrix_counts,
            "matrix_pct": matrix_pct,
            "shared_topics": shared_topics,
            "unique_topics": unique_topics,
            "yearly_topics": yearly_topics,
        }

    # ------------------------------------------------------------------
    # 4-5. Citation Flow (Journal-to-Journal Citation Relationships)
    # ------------------------------------------------------------------
    def get_citation_flow(
        self,
        source_ids: Optional[list[str]] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        min_citations: int = 1,
    ) -> dict[str, Any]:
        """
        Compute directed journal-to-journal citation flows from `citations`
        where both citing and cited works exist in the local `works` table
        (with transparent coverage stats for unresolved external references).
        """
        clauses = ["w_citing.primary_source_id IS NOT NULL"]
        params: list[Any] = []
        if source_ids:
            ph = ",".join("?" for _ in source_ids)
            clauses.append(f"(w_citing.primary_source_id IN ({ph}) OR w_cited.primary_source_id IN ({ph}))")
            params.extend(source_ids)
            params.extend(source_ids)
        if year_start is not None:
            clauses.append("w_citing.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w_citing.publication_year <= ?")
            params.append(int(year_end))

        with db_session(self.db_path) as conn:
            total_raw_refs = conn.execute("SELECT COUNT(*) FROM citations").fetchone()[0]

            flow_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT s_citing.id AS citing_source_id,
                           s_citing.display_name AS citing_journal,
                           s_cited.id AS cited_source_id,
                           s_cited.display_name AS cited_journal,
                           COUNT(*) AS citation_count
                    FROM citations c
                    JOIN works w_citing ON c.citing_work_id = w_citing.id
                    JOIN works w_cited ON c.cited_work_id = w_cited.id
                    JOIN sources s_citing ON w_citing.primary_source_id = s_citing.id
                    JOIN sources s_cited ON w_cited.primary_source_id = s_cited.id
                    WHERE {' AND '.join(clauses)}
                    GROUP BY s_citing.id, s_cited.id
                    HAVING COUNT(*) >= ?
                    ORDER BY citation_count DESC
                    """,
                    params + [int(min_citations)],
                ).fetchall()
            ]

        flows_df = pd.DataFrame(flow_rows)
        resolved_edges = int(flows_df["citation_count"].sum()) if not flows_df.empty else 0

        top_citing = (
            flows_df.groupby("citing_journal", as_index=False)["citation_count"]
            .sum()
            .sort_values("citation_count", ascending=False)
            if not flows_df.empty
            else pd.DataFrame()
        )
        top_cited = (
            flows_df.groupby("cited_journal", as_index=False)["citation_count"]
            .sum()
            .sort_values("citation_count", ascending=False)
            if not flows_df.empty
            else pd.DataFrame()
        )

        return {
            "flows": flows_df,
            "total_raw_references": int(total_raw_refs),
            "resolved_journal_citations": resolved_edges,
            "top_citing": top_citing,
            "top_cited": top_cited,
        }
