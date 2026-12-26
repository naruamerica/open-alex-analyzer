"""Phase 4 Research Intelligence: Hot Paper Finder, Research Trend Detector, Emerging Topics, Topic Analysis."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from src.analytics.common_filters import LocalFilter
from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session

try:
    from sklearn.decomposition import LatentDirichletAllocation, NMF
    from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False


def _parse_pub_date(pub_date: Optional[str], pub_year: Optional[int]) -> Optional[date]:
    if pub_date:
        try:
            return date.fromisoformat(str(pub_date)[:10])
        except ValueError:
            pass
    if pub_year is not None:
        try:
            return date(int(pub_year), 7, 1)
        except ValueError:
            return None
    return None


def _latest_calendar_year_cites(counts_by_year_json: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """Return (latest_year, cited_by_count) from OpenAlex counts_by_year without fabricating monthly data."""
    if not counts_by_year_json:
        return None, None
    try:
        entries = json.loads(counts_by_year_json)
    except (json.JSONDecodeError, TypeError):
        return None, None
    valid = [
        (int(e["year"]), int(e["cited_by_count"]))
        for e in entries
        if isinstance(e, dict) and isinstance(e.get("year"), int) and isinstance(e.get("cited_by_count"), int)
    ]
    if not valid:
        return None, None
    valid.sort(key=lambda x: x[0], reverse=True)
    return valid[0]


def _extract_work_keywords(keywords_json: Optional[str], title: Optional[str]) -> list[str]:
    kws: list[str] = []
    if keywords_json:
        try:
            items = json.loads(keywords_json)
            for item in items:
                name = item.get("display_name") if isinstance(item, dict) else None
                if name:
                    kws.append(str(name).strip().lower())
        except (json.JSONDecodeError, TypeError):
            pass
    if not kws and title:
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9\-]{3,}", str(title).lower())
        stop = {
            "with", "from", "that", "this", "using", "based", "study", "analysis",
            "review", "effect", "effects", "patients", "clinical", "associated",
            "between", "during", "after", "among", "into", "over", "their", "have",
            "results", "methods", "model", "human", "cells", "cell", "cancer",
        }
        kws = [t for t in tokens if t not in stop]
    return kws


class ResearchIntelligenceAnalyzer:
    """Analytics engine for Hot Papers, Trends (TF-IDF/NMF/LDA/Burst), Emerging Topics, and Topic Analysis."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path

    # ------------------------------------------------------------------
    # 4-6. Hot Paper Finder
    # ------------------------------------------------------------------
    def find_hot_papers(
        self,
        flt: LocalFilter,
        field_name: Optional[str] = None,
        recent_years_window: int = 3,
        emerging_years_window: int = 2,
        reference_date: Optional[date] = None,
    ) -> dict[str, Any]:
        today = reference_date or datetime.now(timezone.utc).date()
        where_sql, params = flt.to_sql_where("w")
        if field_name:
            where_sql += " AND t.field_name = ?"
            params.append(field_name)

        with db_session(self.db_path) as conn:
            works_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id, w.title, w.doi, w.publication_year, w.publication_date,
                           w.type, w.cited_by_count, w.fwci,
                           w.citation_normalized_percentile,
                           w.is_in_top_1_percent, w.is_in_top_10_percent,
                           w.is_oa, w.oa_status, w.counts_by_year_json,
                           w.updated_at,
                           s.display_name AS journal_name,
                           t.display_name AS primary_topic, t.field_name
                    FROM works w
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    """,
                    params,
                ).fetchall()
            ]

            if not works_rows:
                return {
                    "all_works": pd.DataFrame(),
                    "all_time": pd.DataFrame(),
                    "recent": pd.DataFrame(),
                    "emerging": pd.DataFrame(),
                    "has_12m_snapshots": False,
                }

            work_ids = [r["id"] for r in works_rows]
            ph = ",".join("?" for _ in work_ids)

            # Fetch top authors per work (ordered)
            auth_rows = conn.execute(
                f"""
                SELECT wa.work_id, a.display_name, wa.author_order
                FROM work_authorships wa
                JOIN authors a ON wa.author_id = a.id
                WHERE wa.work_id IN ({ph})
                ORDER BY wa.work_id, wa.author_order ASC
                """,
                work_ids,
            ).fetchall()

            authors_by_work: dict[str, list[str]] = defaultdict(list)
            for row in auth_rows:
                if len(authors_by_work[row["work_id"]]) < 5:
                    authors_by_work[row["work_id"]].append(row["display_name"])

            # Fetch citation snapshots to compute MEASURED 12-month delta when >=300 days span exists
            snap_rows = conn.execute(
                f"""
                SELECT work_id, snapshot_date, cited_by_count
                FROM citation_snapshots
                WHERE work_id IN ({ph})
                ORDER BY work_id, snapshot_date ASC
                """,
                work_ids,
            ).fetchall()

        snaps_by_work: dict[str, list[tuple[date, int]]] = defaultdict(list)
        for row in snap_rows:
            try:
                d = date.fromisoformat(str(row["snapshot_date"])[:10])
                snaps_by_work[row["work_id"]].append((d, int(row["cited_by_count"])))
            except ValueError:
                continue

        has_any_12m_snapshot = False
        enriched = []
        for r in works_rows:
            wid = r["id"]
            pdate = _parse_pub_date(r.get("publication_date"), r.get("publication_year"))
            if pdate is not None:
                elapsed_days = max(1, (today - pdate).days)
                elapsed_months = round(elapsed_days / 30.4375, 1)
                elapsed_years = max(elapsed_days / 365.25, 0.25)
            else:
                elapsed_months = None
                elapsed_years = None

            cites = int(r.get("cited_by_count") or 0)
            velocity = round(cites / elapsed_years, 2) if elapsed_years else None

            # Measured 12-month citation delta ONLY if snapshots span >= 300 days
            measured_12m: Optional[int] = None
            snaps = snaps_by_work.get(wid, [])
            if len(snaps) >= 2:
                latest_d, latest_c = snaps[-1]
                # Find snapshot closest to 365 days prior (between 300 and 430 days)
                candidates = [
                    (abs((latest_d - d).days - 365), d, c)
                    for d, c in snaps[:-1]
                    if 300 <= (latest_d - d).days <= 430
                ]
                if candidates:
                    candidates.sort(key=lambda x: x[0])
                    measured_12m = max(0, latest_c - candidates[0][2])
                    has_any_12m_snapshot = True

            latest_yr, latest_yr_cites = _latest_calendar_year_cites(r.get("counts_by_year_json"))

            auth_list = authors_by_work.get(wid, [])
            auth_str = ", ".join(auth_list) + (" et al." if len(auth_list) >= 5 else "")

            cnp = r.get("citation_normalized_percentile")
            cnp_pct = round(float(cnp) * 100.0, 1) if cnp is not None else None

            enriched.append(
                {
                    "id": wid,
                    "title": r["title"],
                    "authors": auth_str,
                    "journal_name": r["journal_name"],
                    "publication_year": r["publication_year"],
                    "doi": r["doi"],
                    "type": r["type"],
                    "field_name": r["field_name"],
                    "primary_topic": r["primary_topic"],
                    "cited_by_count": cites,
                    "measured_last_12m_citations": measured_12m,
                    "latest_calendar_year": latest_yr,
                    "latest_calendar_year_citations": latest_yr_cites,
                    "elapsed_months": elapsed_months,
                    "citation_velocity_per_year": velocity,
                    "fwci": round(float(r["fwci"]), 2) if r["fwci"] is not None else None,
                    "citation_percentile": cnp_pct,
                    "is_oa": bool(r["is_oa"] == 1),
                    "oa_status": r["oa_status"],
                    "updated_at": r["updated_at"],
                }
            )

        df = pd.DataFrame(enriched)

        # 1. All-time Hot Papers: total citations + FWCI
        all_time = df.sort_values(
            by=["cited_by_count", "fwci"], ascending=[False, False], na_position="last"
        ).reset_index(drop=True)

        # 2. Recent Hot Papers: published within recent_years_window, ranked by velocity & percentile
        recent_cutoff = today.year - recent_years_window
        recent_sub = df[df["publication_year"].fillna(0) >= recent_cutoff].copy()
        recent = recent_sub.sort_values(
            by=["citation_velocity_per_year", "citation_percentile", "cited_by_count"],
            ascending=[False, False, False],
            na_position="last",
        ).reset_index(drop=True)

        # 3. Emerging Hot Papers: very recent (<= emerging_years_window) or high recent-year share
        emerging_cutoff = today.year - emerging_years_window
        em_df = df.copy()
        em_df["recent_share"] = np.where(
            (em_df["cited_by_count"] > 0) & em_df["latest_calendar_year_citations"].notna(),
            em_df["latest_calendar_year_citations"] / em_df["cited_by_count"],
            0.0,
        )
        em_sub = em_df[
            (em_df["publication_year"].fillna(0) >= emerging_cutoff)
            | ((em_df["recent_share"] >= 0.4) & (em_df["cited_by_count"] >= 5))
        ].copy()
        emerging = em_sub.sort_values(
            by=["citation_velocity_per_year", "recent_share", "fwci"],
            ascending=[False, False, False],
            na_position="last",
        ).reset_index(drop=True)

        return {
            "all_works": df,
            "all_time": all_time,
            "recent": recent,
            "emerging": emerging,
            "has_12m_snapshots": has_any_12m_snapshot,
        }

    # ------------------------------------------------------------------
    # 4-7. Research Trend Detector
    # ------------------------------------------------------------------
    def detect_research_trends(
        self,
        flt: LocalFilter,
        method: str = "Keyword Frequency",
        n_topics: int = 5,
        top_n_terms: int = 20,
    ) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id, w.title, w.abstract_text, w.publication_year,
                           w.cited_by_count, w.keywords_json,
                           t.display_name AS primary_topic, t.field_name
                    FROM works w
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    ORDER BY w.publication_year ASC
                    """,
                    params,
                ).fetchall()
            ]

        if not rows:
            return {"works_count": 0, "method": method}

        df = pd.DataFrame(rows)
        valid_years = df["publication_year"].dropna().astype(int)
        year_range = (
            (int(valid_years.min()), int(valid_years.max()))
            if not valid_years.empty
            else (None, None)
        )

        yearly = (
            df.dropna(subset=["publication_year"])
            .groupby("publication_year", as_index=False)
            .agg(works_count=("id", "count"), total_citations=("cited_by_count", "sum"))
            .sort_values("publication_year")
        )

        # Keyword frequency across all works
        kw_counter: Counter[str] = Counter()
        kw_by_year: dict[int, Counter[str]] = defaultdict(Counter)
        for _, row in df.iterrows():
            kws = set(_extract_work_keywords(row.get("keywords_json"), row.get("title")))
            yr = int(row["publication_year"]) if pd.notna(row["publication_year"]) else None
            for kw in kws:
                kw_counter[kw] += 1
                if yr is not None:
                    kw_by_year[yr][kw] += 1

        kw_freq_df = pd.DataFrame(
            [{"keyword": k, "work_count": c} for k, c in kw_counter.most_common(top_n_terms)]
        )

        # Burst detection: compare first half vs second half of year span
        burst_rows = []
        if len(kw_by_year) >= 2:
            sorted_yrs = sorted(kw_by_year.keys())
            mid = max(1, len(sorted_yrs) // 2)
            early_yrs = set(sorted_yrs[:mid])
            late_yrs = set(sorted_yrs[mid:])
            early_docs = int(df[df["publication_year"].isin(early_yrs)].shape[0]) or 1
            late_docs = int(df[df["publication_year"].isin(late_yrs)].shape[0]) or 1

            for kw, total_c in kw_counter.items():
                if total_c < 2:
                    continue
                e_cnt = sum(kw_by_year[y][kw] for y in early_yrs)
                l_cnt = sum(kw_by_year[y][kw] for y in late_yrs)
                e_rate = e_cnt / early_docs
                l_rate = l_cnt / late_docs
                growth_ratio = round((l_rate + 0.005) / (e_rate + 0.005), 2)
                if l_cnt > e_cnt:
                    burst_rows.append(
                        {
                            "keyword": kw,
                            "early_count": e_cnt,
                            "late_count": l_cnt,
                            "total_count": total_c,
                            "burst_ratio": growth_ratio,
                            "early_period": f"{min(early_yrs)}–{max(early_yrs)}",
                            "late_period": f"{min(late_yrs)}–{max(late_yrs)}",
                        }
                    )
        burst_df = (
            pd.DataFrame(burst_rows)
            .sort_values(["burst_ratio", "late_count"], ascending=[False, False])
            .head(top_n_terms)
            .reset_index(drop=True)
            if burst_rows
            else pd.DataFrame()
        )

        # Topic Evolution (OpenAlex primary_topic over years)
        topic_evo = (
            df.dropna(subset=["publication_year", "primary_topic"])
            .groupby(["publication_year", "primary_topic"], as_index=False)
            .agg(works_count=("id", "count"))
            .sort_values(["publication_year", "works_count"], ascending=[True, False])
        )

        # Corpus for TF-IDF / NMF / LDA
        docs = [
            f"{row.get('title') or ''} {row.get('abstract_text') or ''}".strip()
            for _, row in df.iterrows()
        ]
        docs = [d for d in docs if len(d) >= 10]

        tfidf_df = pd.DataFrame()
        model_topics_df = pd.DataFrame()
        model_note = ""

        if method in ("TF-IDF", "NMF", "LDA"):
            if not SKLEARN_AVAILABLE:
                model_note = "scikit-learn is not installed."
            elif len(docs) < 3:
                model_note = (
                    f"{method} 分析には最低3件以上のテキスト（タイトル／抄録）が必要です（現在 {len(docs)} 件）。"
                )
            else:
                effective_topics = max(2, min(int(n_topics), len(docs) - 1, 12))
                if method == "TF-IDF":
                    vec = TfidfVectorizer(
                        stop_words="english",
                        max_features=500,
                        ngram_range=(1, 2),
                        min_df=1,
                    )
                    mat = vec.fit_transform(docs)
                    scores = np.asarray(mat.mean(axis=0)).ravel()
                    terms = vec.get_feature_names_out()
                    top_idx = scores.argsort()[::-1][:top_n_terms]
                    tfidf_df = pd.DataFrame(
                        [
                            {"term": terms[i], "mean_tfidf": round(float(scores[i]), 4)}
                            for i in top_idx
                        ]
                    )
                elif method == "NMF":
                    vec = TfidfVectorizer(
                        stop_words="english",
                        max_features=500,
                        ngram_range=(1, 2),
                        min_df=1,
                    )
                    mat = vec.fit_transform(docs)
                    nmf = NMF(n_components=effective_topics, random_state=42, max_iter=300)
                    W = nmf.fit_transform(mat)
                    H = nmf.components_
                    terms = vec.get_feature_names_out()
                    dom_topics = W.argmax(axis=1)
                    t_rows = []
                    for tidx in range(effective_topics):
                        top_w_idx = H[tidx].argsort()[::-1][:8]
                        t_rows.append(
                            {
                                "topic_cluster": f"NMF Topic {tidx + 1}",
                                "assigned_works": int((dom_topics == tidx).sum()),
                                "top_terms": ", ".join(terms[i] for i in top_w_idx),
                            }
                        )
                    model_topics_df = pd.DataFrame(t_rows)
                elif method == "LDA":
                    vec = CountVectorizer(
                        stop_words="english",
                        max_features=500,
                        min_df=1,
                    )
                    mat = vec.fit_transform(docs)
                    lda = LatentDirichletAllocation(
                        n_components=effective_topics, random_state=42, max_iter=20
                    )
                    W = lda.fit_transform(mat)
                    terms = vec.get_feature_names_out()
                    dom_topics = W.argmax(axis=1)
                    t_rows = []
                    for tidx in range(effective_topics):
                        top_w_idx = lda.components_[tidx].argsort()[::-1][:8]
                        t_rows.append(
                            {
                                "topic_cluster": f"LDA Topic {tidx + 1}",
                                "assigned_works": int((dom_topics == tidx).sum()),
                                "top_terms": ", ".join(terms[i] for i in top_w_idx),
                            }
                        )
                    model_topics_df = pd.DataFrame(t_rows)

        return {
            "works_count": len(df),
            "year_range": year_range,
            "method": method,
            "yearly": yearly,
            "keyword_freq": kw_freq_df,
            "burst_keywords": burst_df,
            "topic_evolution": topic_evo,
            "tfidf_terms": tfidf_df,
            "model_topics": model_topics_df,
            "model_note": model_note,
        }

    # ------------------------------------------------------------------
    # 4-8. Emerging Research Topics (Growth + Continuity Multi-Factor Score)
    # ------------------------------------------------------------------
    def detect_emerging_topics(
        self,
        flt: LocalFilter,
        min_total_works: int = 2,
    ) -> dict[str, Any]:
        where_sql, params = flt.to_sql_where("w")
        with db_session(self.db_path) as conn:
            work_topic_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT w.id AS work_id, w.publication_year, w.cited_by_count,
                           t.id AS topic_id, t.display_name AS topic_name, t.field_name
                    FROM works w
                    JOIN work_topics wt ON wt.work_id = w.id AND wt.is_primary = 1
                    JOIN topics t ON wt.topic_id = t.id
                    WHERE w.publication_year IS NOT NULL AND {where_sql}
                    """,
                    params,
                ).fetchall()
            ]
            if not work_topic_rows:
                return {"topics": pd.DataFrame(), "period_split": None}

            work_ids = list({r["work_id"] for r in work_topic_rows})
            ph = ",".join("?" for _ in work_ids)

            auth_rows = conn.execute(
                f"SELECT DISTINCT work_id, author_id FROM work_authorships WHERE work_id IN ({ph})",
                work_ids,
            ).fetchall()
            inst_rows = conn.execute(
                f"SELECT DISTINCT work_id, institution_id, country_code FROM work_institutions WHERE work_id IN ({ph})",
                work_ids,
            ).fetchall()

        authors_by_work: dict[str, set[str]] = defaultdict(set)
        for r in auth_rows:
            authors_by_work[r["work_id"]].add(r["author_id"])

        insts_by_work: dict[str, set[str]] = defaultdict(set)
        countries_by_work: dict[str, set[str]] = defaultdict(set)
        for r in inst_rows:
            insts_by_work[r["work_id"]].add(r["institution_id"])
            if r["country_code"]:
                countries_by_work[r["work_id"]].add(r["country_code"])

        df = pd.DataFrame(work_topic_rows)
        years = sorted(df["publication_year"].dropna().astype(int).unique().tolist())
        if len(years) < 2:
            return {
                "topics": pd.DataFrame(),
                "period_split": None,
                "insufficient_years": True,
            }

        mid = len(years) // 2
        early_years = set(years[:mid])
        late_years = set(years[mid:])
        period_split = (
            f"{min(early_years)}–{max(early_years)}",
            f"{min(late_years)}–{max(late_years)}",
        )

        records = []
        for (tid, tname, fname), grp in df.groupby(["topic_id", "topic_name", "field_name"], dropna=False):
            if len(grp) < min_total_works:
                continue
            e_grp = grp[grp["publication_year"].isin(early_years)]
            l_grp = grp[grp["publication_year"].isin(late_years)]

            e_works = len(e_grp)
            l_works = len(l_grp)
            work_growth_rate = round((l_works - e_works) / max(1, e_works), 2)

            e_cites = int(e_grp["cited_by_count"].fillna(0).sum())
            l_cites = int(l_grp["cited_by_count"].fillna(0).sum())
            cite_growth = l_cites - e_cites

            e_authors = set().union(*(authors_by_work[w] for w in e_grp["work_id"])) if e_works else set()
            l_authors = set().union(*(authors_by_work[w] for w in l_grp["work_id"])) if l_works else set()
            author_growth = len(l_authors) - len(e_authors)

            e_insts = set().union(*(insts_by_work[w] for w in e_grp["work_id"])) if e_works else set()
            l_insts = set().union(*(insts_by_work[w] for w in l_grp["work_id"])) if l_works else set()
            inst_growth = len(l_insts) - len(e_insts)

            e_intl = sum(1 for w in e_grp["work_id"] if len(countries_by_work[w]) >= 2)
            l_intl = sum(1 for w in l_grp["work_id"] if len(countries_by_work[w]) >= 2)
            intl_growth = l_intl - e_intl

            active_years = int(grp["publication_year"].nunique())
            continuity_ratio = round(active_years / len(years), 2)

            # Transparent composite emerging score rewarding growth + actor expansion + continuity
            emerging_score = round(
                (work_growth_rate * 2.0)
                + (1.0 if author_growth > 0 else 0.0)
                + (1.0 if inst_growth > 0 else 0.0)
                + (0.5 if intl_growth > 0 else 0.0)
                + (0.5 if cite_growth > 0 else 0.0)
                + (continuity_ratio * 1.5),
                2,
            )

            records.append(
                {
                    "topic_id": tid,
                    "topic_name": tname,
                    "field_name": fname,
                    "total_works": int(len(grp)),
                    "early_works": e_works,
                    "late_works": l_works,
                    "work_growth_rate": work_growth_rate,
                    "citation_delta": cite_growth,
                    "author_delta": author_growth,
                    "institution_delta": inst_growth,
                    "intl_collab_delta": intl_growth,
                    "active_years": active_years,
                    "continuity_ratio": continuity_ratio,
                    "emerging_score": emerging_score,
                }
            )

        out = (
            pd.DataFrame(records)
            .sort_values(["emerging_score", "work_growth_rate", "late_works"], ascending=[False, False, False])
            .reset_index(drop=True)
            if records
            else pd.DataFrame()
        )
        return {
            "topics": out,
            "period_split": period_split,
            "insufficient_years": False,
        }

    # ------------------------------------------------------------------
    # Topic Analysis (Hierarchical Domain -> Field -> Subfield -> Topic)
    # ------------------------------------------------------------------
    def get_topic_analysis(self, flt: LocalFilter, level: str = "topic") -> pd.DataFrame:
        level_col = {
            "domain": "t.domain_name",
            "field": "t.field_name",
            "subfield": "t.subfield_name",
            "topic": "t.display_name",
        }.get(level, "t.display_name")

        where_sql, params = flt.to_sql_where("w")
        sql = f"""
            SELECT COALESCE({level_col}, 'Unknown') AS category_name,
                   COUNT(DISTINCT w.id) AS works_count,
                   SUM(w.cited_by_count) AS total_citations,
                   AVG(w.cited_by_count) AS avg_citations,
                   AVG(w.fwci) AS avg_openalex_fwci,
                   AVG(CASE WHEN w.is_oa = 1 THEN 100.0 ELSE 0.0 END) AS oa_rate
            FROM works w
            JOIN work_topics wt ON wt.work_id = w.id AND wt.is_primary = 1
            JOIN topics t ON wt.topic_id = t.id
            WHERE {where_sql}
            GROUP BY category_name
            ORDER BY works_count DESC, total_citations DESC
        """
        with db_session(self.db_path) as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        df["avg_citations"] = df["avg_citations"].round(2)
        df["avg_openalex_fwci"] = df["avg_openalex_fwci"].round(2)
        df["oa_rate"] = df["oa_rate"].round(1)
        return df
