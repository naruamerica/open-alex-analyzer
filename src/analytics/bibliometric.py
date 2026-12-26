"""Phase 2 Bibliometric Analysis: Author, Institution, Country, and Citation Analytics."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.analytics.common_filters import LocalFilter
from src.analytics.metrics import (
    compute_dataset_relative_citation_index,
    compute_h_index,
)
from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session


class BibliometricAnalyzer:
    """Runs reproducible bibliometric analyses strictly on persisted SQLite records."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path

    def get_filtered_works_df(self, flt: LocalFilter) -> pd.DataFrame:
        where_sql, params = flt.to_sql_where("w")
        sql = f"""
            SELECT w.id, w.doi, w.title, w.publication_year, w.publication_date,
                   w.type, w.cited_by_count, w.fwci, w.citation_normalized_percentile,
                   w.is_in_top_1_percent, w.is_in_top_10_percent,
                   w.is_oa, w.oa_status, w.primary_source_id,
                   s.display_name AS journal_name,
                   t.id AS primary_topic_id, t.display_name AS primary_topic,
                   t.subfield_name, t.field_name, t.domain_name,
                   w.counts_by_year_json, w.updated_at
            FROM works w
            LEFT JOIN sources s ON w.primary_source_id = s.id
            LEFT JOIN topics t ON w.primary_topic_id = t.id
            WHERE {where_sql}
            ORDER BY w.cited_by_count DESC, w.publication_year DESC
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------
    # 4-9. Author Analysis (Disambiguated by OpenAlex Author ID)
    # ------------------------------------------------------------------
    def search_authors(
        self,
        flt: LocalFilter,
        name_or_id: str = "",
        limit: Optional[int] = None,
    ) -> pd.DataFrame:
        """Rank authors within the filtered dataset, strictly grouped by OpenAlex Author ID."""
        where_sql, params = flt.to_sql_where("w")
        extra_clause = ""
        if name_or_id.strip():
            q = name_or_id.strip()
            extra_clause = " AND (a.display_name LIKE ? OR a.id LIKE ?)"
            params.extend([f"%{q}%", f"%{q}%"])

        sql = f"""
            SELECT a.id AS author_id,
                   a.display_name AS author_name,
                   a.orcid,
                   w.id AS work_id,
                   w.cited_by_count,
                   w.fwci,
                   w.publication_year
            FROM work_authorships wa
            JOIN authors a ON wa.author_id = a.id
            JOIN works w ON wa.work_id = w.id
            WHERE {where_sql} {extra_clause}
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows).drop_duplicates(subset=["author_id", "work_id"])
        records = []
        for author_id, grp in df.groupby("author_id"):
            cites = grp["cited_by_count"].fillna(0).tolist()
            fwci_vals = grp["fwci"].dropna()
            records.append(
                {
                    "author_id": author_id,
                    "author_name": grp["author_name"].iloc[0],
                    "orcid": grp["orcid"].iloc[0],
                    "works_count": int(len(grp)),
                    "total_citations": int(sum(cites)),
                    "avg_citations": round(float(sum(cites) / len(grp)), 2),
                    "dataset_h_index": compute_h_index(cites),
                    "avg_fwci": round(float(fwci_vals.mean()), 2) if not fwci_vals.empty else None,
                    "first_year": int(grp["publication_year"].min()) if grp["publication_year"].notna().any() else None,
                    "last_year": int(grp["publication_year"].max()) if grp["publication_year"].notna().any() else None,
                }
            )
        out = pd.DataFrame(records).sort_values(
            by=["works_count", "total_citations"], ascending=[False, False]
        )
        if limit is not None:
            out = out.head(limit)
        return out.reset_index(drop=True)

    def get_author_profile(self, author_id: str, flt: LocalFilter) -> dict[str, Any]:
        """Detailed single-author analysis strictly keyed by OpenAlex Author ID."""
        where_sql, params = flt.to_sql_where("w")
        params_with_auth = [author_id] + params

        with db_session(self.db_path) as conn:
            author_row = conn.execute(
                "SELECT id, display_name, orcid, works_count, cited_by_count, h_index FROM authors WHERE id = ?",
                (author_id,),
            ).fetchone()
            if not author_row:
                return {}

            works_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT w.id, w.title, w.publication_year, w.cited_by_count,
                           w.fwci, w.type, w.is_oa, w.doi,
                           s.display_name AS journal_name,
                           t.display_name AS primary_topic, t.field_name,
                           w.updated_at
                    FROM work_authorships wa
                    JOIN works w ON wa.work_id = w.id
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE wa.author_id = ? AND {where_sql}
                    ORDER BY w.publication_year DESC, w.cited_by_count DESC
                    """,
                    params_with_auth,
                ).fetchall()
            ]
            work_ids = [r["id"] for r in works_rows]
            if not work_ids:
                return {"author": dict(author_row), "works": pd.DataFrame()}

            placeholders = ",".join("?" for _ in work_ids)

            coauthors = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT a.id AS coauthor_id, a.display_name AS coauthor_name,
                           COUNT(DISTINCT wa.work_id) AS coauthored_works
                    FROM work_authorships wa
                    JOIN authors a ON wa.author_id = a.id
                    WHERE wa.work_id IN ({placeholders}) AND wa.author_id != ?
                    GROUP BY a.id
                    ORDER BY coauthored_works DESC
                    LIMIT 25
                    """,
                    work_ids + [author_id],
                ).fetchall()
            ]

            affiliations = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id AS institution_id, i.display_name AS institution_name,
                           i.country_code, COUNT(DISTINCT wi.work_id) AS works_count
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    WHERE wi.work_id IN ({placeholders}) AND wi.author_id = ?
                    GROUP BY i.id
                    ORDER BY works_count DESC
                    """,
                    work_ids + [author_id],
                ).fetchall()
            ]

            topics = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT t.display_name AS topic_name, t.field_name,
                           COUNT(DISTINCT wt.work_id) AS works_count
                    FROM work_topics wt
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE wt.work_id IN ({placeholders})
                    GROUP BY t.id
                    ORDER BY works_count DESC
                    LIMIT 15
                    """,
                    work_ids,
                ).fetchall()
            ]

        works_df = pd.DataFrame(works_rows)
        yearly_df = (
            works_df.dropna(subset=["publication_year"])
            .groupby("publication_year", as_index=False)
            .agg(works_count=("id", "count"), total_citations=("cited_by_count", "sum"))
            .sort_values("publication_year")
        )
        topic_evolution_df = (
            works_df.dropna(subset=["publication_year", "primary_topic"])
            .groupby(["publication_year", "primary_topic"], as_index=False)
            .agg(works_count=("id", "count"))
            .sort_values(["publication_year", "works_count"], ascending=[True, False])
        )

        return {
            "author": dict(author_row),
            "dataset_works_count": len(works_df),
            "dataset_total_citations": int(works_df["cited_by_count"].fillna(0).sum()),
            "dataset_h_index": compute_h_index(works_df["cited_by_count"].tolist()),
            "works": works_df,
            "yearly": yearly_df,
            "coauthors": pd.DataFrame(coauthors),
            "affiliations": pd.DataFrame(affiliations),
            "topics": pd.DataFrame(topics),
            "topic_evolution": topic_evolution_df,
        }

    # ------------------------------------------------------------------
    # 4-10. Institution Analysis (Full & Fractional Counting)
    # ------------------------------------------------------------------
    def get_institution_ranking(
        self,
        flt: LocalFilter,
        counting: str = "full",
        name_filter: str = "",
        limit: Optional[int] = None,
    ) -> pd.DataFrame:
        where_sql, params = flt.to_sql_where("w")
        sql = f"""
            SELECT DISTINCT wi.work_id, wi.institution_id,
                   i.display_name AS institution_name,
                   i.country_code, i.type AS institution_type,
                   w.cited_by_count, w.fwci, w.publication_year
            FROM work_institutions wi
            JOIN institutions i ON wi.institution_id = i.id
            JOIN works w ON wi.work_id = w.id
            WHERE {where_sql}
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame(rows)
        # Weight per work for fractional counting
        inst_per_work = df.groupby("work_id")["institution_id"].transform("nunique")
        df["weight"] = 1.0 / inst_per_work if counting == "fractional" else 1.0
        df["weighted_citations"] = df["cited_by_count"].fillna(0) * df["weight"]

        if name_filter.strip():
            mask = df["institution_name"].str.contains(name_filter.strip(), case=False, na=False)
            df = df[mask]
            if df.empty:
                return pd.DataFrame()

        agg = (
            df.groupby(["institution_id", "institution_name", "country_code", "institution_type"], dropna=False)
            .agg(
                works_count=("weight", "sum"),
                total_citations=("weighted_citations", "sum"),
                avg_fwci=("fwci", "mean"),
            )
            .reset_index()
        )
        agg["avg_citations"] = (agg["total_citations"] / agg["works_count"].replace(0, 1)).round(2)
        agg["works_count"] = agg["works_count"].round(2)
        agg["total_citations"] = agg["total_citations"].round(2)
        agg["avg_fwci"] = agg["avg_fwci"].round(2)
        ranked = agg.sort_values(by=["works_count", "total_citations"], ascending=[False, False])
        if limit is not None:
            ranked = ranked.head(limit)
        return ranked.reset_index(drop=True)

    def get_institution_profile(self, institution_id: str, flt: LocalFilter) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            inst_row = conn.execute(
                "SELECT id, display_name, ror, country_code, type FROM institutions WHERE id = ?",
                (institution_id,),
            ).fetchone()
            if not inst_row:
                return {}

            works_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT w.id, w.title, w.publication_year, w.cited_by_count,
                           w.fwci, w.is_oa, s.display_name AS journal_name,
                           t.display_name AS primary_topic
                    FROM work_institutions wi
                    JOIN works w ON wi.work_id = w.id
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE wi.institution_id = ? AND {where_sql}
                    ORDER BY w.cited_by_count DESC
                    """,
                    [institution_id] + params,
                ).fetchall()
            ]
            work_ids = [r["id"] for r in works_rows]
            if not work_ids:
                return {"institution": dict(inst_row), "works": pd.DataFrame()}

            placeholders = ",".join("?" for _ in work_ids)

            key_authors = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT a.id AS author_id, a.display_name AS author_name,
                           COUNT(DISTINCT wi.work_id) AS works_count
                    FROM work_institutions wi
                    JOIN authors a ON wi.author_id = a.id
                    WHERE wi.institution_id = ? AND wi.work_id IN ({placeholders})
                    GROUP BY a.id
                    ORDER BY works_count DESC
                    LIMIT 20
                    """,
                    [institution_id] + work_ids,
                ).fetchall()
            ]

            partner_insts = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id AS institution_id, i.display_name AS institution_name,
                           i.country_code, COUNT(DISTINCT wi.work_id) AS joint_works
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    WHERE wi.work_id IN ({placeholders}) AND wi.institution_id != ?
                    GROUP BY i.id
                    ORDER BY joint_works DESC
                    LIMIT 25
                    """,
                    work_ids + [institution_id],
                ).fetchall()
            ]

            partner_countries = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT wi.country_code, COUNT(DISTINCT wi.work_id) AS joint_works
                    FROM work_institutions wi
                    WHERE wi.work_id IN ({placeholders})
                      AND wi.country_code IS NOT NULL
                      AND wi.institution_id != ?
                    GROUP BY wi.country_code
                    ORDER BY joint_works DESC
                    """,
                    work_ids + [institution_id],
                ).fetchall()
            ]

            own_country = inst_row["country_code"]
            intl_works = 0
            if own_country:
                intl_works = conn.execute(
                    f"""
                    SELECT COUNT(DISTINCT wi.work_id)
                    FROM work_institutions wi
                    WHERE wi.work_id IN ({placeholders})
                      AND wi.country_code IS NOT NULL
                      AND wi.country_code != ?
                    """,
                    work_ids + [own_country],
                ).fetchone()[0]

            topics = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT t.display_name AS topic_name, t.field_name,
                           COUNT(DISTINCT wt.work_id) AS works_count
                    FROM work_topics wt
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE wt.work_id IN ({placeholders})
                    GROUP BY t.id
                    ORDER BY works_count DESC
                    LIMIT 15
                    """,
                    work_ids,
                ).fetchall()
            ]

        works_df = pd.DataFrame(works_rows)
        yearly_df = (
            works_df.dropna(subset=["publication_year"])
            .groupby("publication_year", as_index=False)
            .agg(works_count=("id", "count"), total_citations=("cited_by_count", "sum"))
            .sort_values("publication_year")
        )
        return {
            "institution": dict(inst_row),
            "works_count": len(works_df),
            "total_citations": int(works_df["cited_by_count"].fillna(0).sum()),
            "international_works": int(intl_works),
            "international_rate": round(100.0 * intl_works / len(works_df), 1) if len(works_df) else 0.0,
            "works": works_df,
            "yearly": yearly_df,
            "key_authors": pd.DataFrame(key_authors),
            "partner_institutions": pd.DataFrame(partner_insts),
            "partner_countries": pd.DataFrame(partner_countries),
            "topics": pd.DataFrame(topics),
        }

    # ------------------------------------------------------------------
    # 4-11. Country Analysis (Full & Fractional Counting + Collaboration)
    # ------------------------------------------------------------------
    def get_country_analysis(
        self,
        flt: LocalFilter,
        counting: str = "full",
    ) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        sql = f"""
            SELECT DISTINCT wi.work_id, wi.country_code,
                   w.publication_year, w.cited_by_count, w.fwci,
                   t.field_name
            FROM work_institutions wi
            JOIN works w ON wi.work_id = w.id
            LEFT JOIN topics t ON w.primary_topic_id = t.id
            WHERE wi.country_code IS NOT NULL AND {where_sql}
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        if not rows:
            return {
                "ranking": pd.DataFrame(),
                "yearly": pd.DataFrame(),
                "fields": pd.DataFrame(),
                "collaborations": pd.DataFrame(),
            }

        df = pd.DataFrame(rows)
        countries_per_work = df.groupby("work_id")["country_code"].transform("nunique")
        df["weight"] = 1.0 / countries_per_work if counting == "fractional" else 1.0
        df["weighted_citations"] = df["cited_by_count"].fillna(0) * df["weight"]

        ranking = (
            df.groupby("country_code", as_index=False)
            .agg(
                works_count=("weight", "sum"),
                total_citations=("weighted_citations", "sum"),
                avg_fwci=("fwci", "mean"),
            )
            .sort_values(by=["works_count", "total_citations"], ascending=[False, False])
            .reset_index(drop=True)
        )
        ranking["avg_citations"] = (
            ranking["total_citations"] / ranking["works_count"].replace(0, 1)
        ).round(2)
        ranking["works_count"] = ranking["works_count"].round(2)
        ranking["total_citations"] = ranking["total_citations"].round(2)
        ranking["avg_fwci"] = ranking["avg_fwci"].round(2)

        yearly = (
            df.dropna(subset=["publication_year"])
            .groupby(["publication_year", "country_code"], as_index=False)
            .agg(works_count=("weight", "sum"))
            .sort_values("publication_year")
        )
        yearly["works_count"] = yearly["works_count"].round(2)

        fields = (
            df.dropna(subset=["field_name"])
            .groupby(["country_code", "field_name"], as_index=False)
            .agg(works_count=("weight", "sum"))
            .sort_values("works_count", ascending=False)
        )
        fields["works_count"] = fields["works_count"].round(2)

        # International collaboration pairs
        pair_counter: Counter[tuple[str, str]] = Counter()
        for _, grp in df.groupby("work_id"):
            cs = sorted(grp["country_code"].dropna().unique().tolist())
            if len(cs) >= 2:
                for a, b in combinations(cs, 2):
                    pair_counter[(a, b)] += 1

        collab_rows = [
            {"country_a": a, "country_b": b, "joint_works": cnt}
            for (a, b), cnt in pair_counter.most_common(100)
        ]

        return {
            "ranking": ranking,
            "yearly": yearly,
            "fields": fields,
            "collaborations": pd.DataFrame(collab_rows),
        }

    def get_country_detail(self, country_code: str, flt: LocalFilter) -> dict[str, pd.DataFrame]:
        """Top institutions and authors for a specific country."""
        cc = country_code.strip().upper()
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            top_insts = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id AS institution_id, i.display_name AS institution_name,
                           COUNT(DISTINCT wi.work_id) AS works_count,
                           SUM(w.cited_by_count) AS total_citations
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    JOIN works w ON wi.work_id = w.id
                    WHERE wi.country_code = ? AND {where_sql}
                    GROUP BY i.id
                    ORDER BY works_count DESC
                    LIMIT 20
                    """,
                    [cc] + params,
                ).fetchall()
            ]
            top_authors = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT a.id AS author_id, a.display_name AS author_name,
                           COUNT(DISTINCT wi.work_id) AS works_count,
                           SUM(w.cited_by_count) AS total_citations
                    FROM work_institutions wi
                    JOIN authors a ON wi.author_id = a.id
                    JOIN works w ON wi.work_id = w.id
                    WHERE wi.country_code = ? AND {where_sql}
                    GROUP BY a.id
                    ORDER BY works_count DESC
                    LIMIT 20
                    """,
                    [cc] + params,
                ).fetchall()
            ]
        return {
            "top_institutions": pd.DataFrame(top_insts),
            "top_authors": pd.DataFrame(top_authors),
        }

    # ------------------------------------------------------------------
    # 4-12. Citation Analysis (OpenAlex FWCI + Custom Cohort Index + Longitudinal)
    # ------------------------------------------------------------------
    def get_citation_analysis(self, flt: LocalFilter) -> dict[str, Any]:
        works_df = self.get_filtered_works_df(flt)
        if works_df.empty:
            return {"works": works_df}

        works_df["cited_by_count"] = works_df["cited_by_count"].fillna(0).astype(int)
        works_df["dataset_relative_ci"] = compute_dataset_relative_citation_index(works_df).round(2)

        by_year = (
            works_df.dropna(subset=["publication_year"])
            .groupby("publication_year", as_index=False)
            .agg(
                works_count=("id", "count"),
                total_citations=("cited_by_count", "sum"),
                mean_citations=("cited_by_count", "mean"),
                median_citations=("cited_by_count", "median"),
                mean_openalex_fwci=("fwci", "mean"),
            )
            .sort_values("publication_year")
        )
        by_year["mean_citations"] = by_year["mean_citations"].round(2)
        by_year["mean_openalex_fwci"] = by_year["mean_openalex_fwci"].round(2)

        by_field = (
            works_df.assign(field_label=works_df["field_name"].fillna("Unknown"))
            .groupby("field_label", as_index=False)
            .agg(
                works_count=("id", "count"),
                total_citations=("cited_by_count", "sum"),
                mean_citations=("cited_by_count", "mean"),
                median_citations=("cited_by_count", "median"),
                mean_openalex_fwci=("fwci", "mean"),
            )
            .sort_values("total_citations", ascending=False)
        )
        by_field["mean_citations"] = by_field["mean_citations"].round(2)
        by_field["mean_openalex_fwci"] = by_field["mean_openalex_fwci"].round(2)

        # Citation trajectory over calendar years using OpenAlex `counts_by_year`
        cites_per_calendar_year: dict[int, int] = defaultdict(int)
        for raw_json in works_df["counts_by_year_json"].dropna():
            try:
                entries = json.loads(raw_json)
            except (json.JSONDecodeError, TypeError):
                continue
            for entry in entries:
                yr = entry.get("year")
                cnt = entry.get("cited_by_count")
                if isinstance(yr, int) and isinstance(cnt, int):
                    cites_per_calendar_year[yr] += cnt

        citation_trajectory = pd.DataFrame(
            [
                {"citation_year": yr, "citations_received": cnt}
                for yr, cnt in sorted(cites_per_calendar_year.items())
            ]
        )

        # Highly cited works: OpenAlex Top 10% / Top 1%
        high_cited = works_df[
            (works_df["is_in_top_10_percent"] == 1) | (works_df["is_in_top_1_percent"] == 1)
        ].copy()

        return {
            "works": works_df,
            "total_works": len(works_df),
            "total_citations": int(works_df["cited_by_count"].sum()),
            "mean_citations": round(float(works_df["cited_by_count"].mean()), 2),
            "median_citations": round(float(works_df["cited_by_count"].median()), 2),
            "dataset_h_index": compute_h_index(works_df["cited_by_count"].tolist()),
            "mean_openalex_fwci": (
                round(float(works_df["fwci"].dropna().mean()), 2)
                if works_df["fwci"].notna().any()
                else None
            ),
            "top_1_pct_count": int((works_df["is_in_top_1_percent"] == 1).sum()),
            "top_10_pct_count": int((works_df["is_in_top_10_percent"] == 1).sum()),
            "by_year": by_year,
            "by_field": by_field,
            "citation_trajectory": citation_trajectory,
            "high_cited": high_cited,
        }
