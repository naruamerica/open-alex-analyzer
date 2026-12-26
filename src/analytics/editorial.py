"""Phase 6 Editorial Intelligence: Research Gap, Special Issue Planner, Discovery, Alerts, Strategy Data."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.analytics.common_filters import LocalFilter
from src.analytics.journal import JournalAnalyzer
from src.analytics.research import ResearchIntelligenceAnalyzer
from src.config.settings import DEFAULT_DB_PATH
from src.database.connection import db_session


class EditorialIntelligenceAnalyzer:
    """Editorial decision-support engine separating observed bibliometric facts from system suggestions."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = db_path
        self.journal_analyzer = JournalAnalyzer(db_path)
        self.research_analyzer = ResearchIntelligenceAnalyzer(db_path)

    # ------------------------------------------------------------------
    # 4-15. Research Gap Finder
    # ------------------------------------------------------------------
    def find_research_gaps(
        self,
        target_source_id: str,
        competitor_source_ids: Optional[list[str]] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        min_global_works: int = 2,
    ) -> dict[str, Any]:
        flt = LocalFilter(year_start=year_start, year_end=year_end)
        em_res = self.research_analyzer.detect_emerging_topics(flt, min_total_works=min_global_works)
        em_df = em_res["topics"]

        clauses = ["wt.is_primary = 1"]
        params: list[Any] = []
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(int(year_end))
        where_sql = " AND ".join(clauses)

        with db_session(self.db_path) as conn:
            rows = conn.execute(
                f"""
                SELECT t.id AS topic_id, t.display_name AS topic_name, t.field_name,
                       w.primary_source_id AS source_id, COUNT(DISTINCT w.id) AS cnt
                FROM works w
                JOIN work_topics wt ON wt.work_id = w.id
                JOIN topics t ON wt.topic_id = t.id
                WHERE {where_sql}
                GROUP BY t.id, w.primary_source_id
                """,
                params,
            ).fetchall()

        if not rows:
            return {"facts_df": pd.DataFrame(), "suggestions_df": pd.DataFrame()}

        comp_set = set(competitor_source_ids or []) - {target_source_id}
        global_counts: dict[str, int] = defaultdict(int)
        target_counts: dict[str, int] = defaultdict(int)
        comp_counts: dict[str, int] = defaultdict(int)
        topic_meta: dict[str, tuple[str, str]] = {}

        for r in rows:
            tid = r["topic_id"]
            sid = r["source_id"]
            cnt = int(r["cnt"])
            topic_meta[tid] = (r["topic_name"], r["field_name"] or "Unknown")
            global_counts[tid] += cnt
            if sid == target_source_id:
                target_counts[tid] += cnt
            elif sid in comp_set:
                comp_counts[tid] += cnt

        em_map = (
            em_df.set_index("topic_id").to_dict(orient="index")
            if not em_df.empty
            else {}
        )

        fact_rows = []
        suggestion_rows = []
        for tid, g_cnt in global_counts.items():
            if g_cnt < min_global_works:
                continue
            t_cnt = target_counts.get(tid, 0)
            c_cnt = comp_counts.get(tid, 0)
            t_name, f_name = topic_meta[tid]
            em_info = em_map.get(tid, {})
            growth_rate = em_info.get("work_growth_rate")
            em_score = em_info.get("emerging_score")

            target_share = round(100.0 * t_cnt / g_cnt, 1)
            comp_share = round(100.0 * c_cnt / g_cnt, 1)

            fact_rows.append(
                {
                    "topic_id": tid,
                    "topic_name": t_name,
                    "field_name": f_name,
                    "dataset_total_works": g_cnt,
                    "target_journal_works": t_cnt,
                    "target_share_pct": target_share,
                    "competitor_works": c_cnt,
                    "competitor_share_pct": comp_share,
                    "work_growth_rate": growth_rate,
                    "emerging_score": em_score,
                }
            )

            # System suggestion rule (explicitly separated from raw observed facts)
            if t_cnt == 0 and (c_cnt > 0 or (growth_rate is not None and growth_rate > 0)):
                priority = "High (Uncovered Growing / Competitor Topic)"
                rationale = (
                    f"Dataset has {g_cnt} works (competitors: {c_cnt}), while target journal has 0 works."
                )
            elif c_cnt > t_cnt and (growth_rate is None or growth_rate >= 0):
                priority = "Medium (Under-represented vs. Competitors)"
                rationale = (
                    f"Competitors published {c_cnt} works vs. {t_cnt} in target journal."
                )
            elif growth_rate is not None and growth_rate >= 0.5 and target_share < 15.0:
                priority = "Medium (Fast-Growing Niche)"
                rationale = (
                    f"Topic growth rate is {growth_rate:+.2f} with low target share ({target_share:.1f}%)."
                )
            else:
                continue

            suggestion_rows.append(
                {
                    "topic_name": t_name,
                    "field_name": f_name,
                    "suggested_priority": priority,
                    "rationale_from_data": rationale,
                    "dataset_total_works": g_cnt,
                    "target_journal_works": t_cnt,
                    "competitor_works": c_cnt,
                    "emerging_score": em_score,
                }
            )

        facts_df = (
            pd.DataFrame(fact_rows)
            .sort_values(["dataset_total_works", "competitor_works"], ascending=[False, False])
            .reset_index(drop=True)
            if fact_rows
            else pd.DataFrame()
        )
        suggestions_df = (
            pd.DataFrame(suggestion_rows)
            .sort_values(
                ["suggested_priority", "dataset_total_works"], ascending=[True, False]
            )
            .reset_index(drop=True)
            if suggestion_rows
            else pd.DataFrame()
        )
        return {
            "facts_df": facts_df,
            "suggestions_df": suggestions_df,
            "period_split": em_res.get("period_split"),
        }

    # ------------------------------------------------------------------
    # 4-16. Special Issue Planner
    # ------------------------------------------------------------------
    def plan_special_issues(
        self,
        flt: LocalFilter,
        top_n_candidates: int = 8,
    ) -> list[dict[str, Any]]:
        em_res = self.research_analyzer.detect_emerging_topics(flt, min_total_works=2)
        em_df = em_res["topics"]

        # Fallback to top topics by volume/FWCI if dataset has only 1 publication year
        if em_df.empty:
            ta = self.research_analyzer.get_topic_analysis(flt, level="topic")
            if ta.empty:
                return []
            candidate_names = ta.head(top_n_candidates)["category_name"].tolist()
            candidate_meta = {
                r["category_name"]: {
                    "total_works": int(r["works_count"]),
                    "work_growth_rate": None,
                    "emerging_score": None,
                }
                for _, r in ta.head(top_n_candidates).iterrows()
            }
        else:
            top_em = em_df.head(top_n_candidates)
            candidate_names = top_em["topic_name"].tolist()
            candidate_meta = {
                r["topic_name"]: {
                    "total_works": int(r["total_works"]),
                    "work_growth_rate": r["work_growth_rate"],
                    "emerging_score": r["emerging_score"],
                }
                for _, r in top_em.iterrows()
            }

        plans: list[dict[str, Any]] = []
        where_sql, params = flt.to_sql_where("w")

        with db_session(self.db_path) as conn:
            for tname in candidate_names:
                work_rows = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT w.id, w.title, w.publication_year, w.cited_by_count, w.fwci,
                               s.display_name AS journal_name, t.field_name, t.subfield_name
                        FROM works w
                        JOIN work_topics wt ON wt.work_id = w.id AND wt.is_primary = 1
                        JOIN topics t ON wt.topic_id = t.id
                        LEFT JOIN sources s ON w.primary_source_id = s.id
                        WHERE t.display_name = ? AND {where_sql}
                        ORDER BY w.cited_by_count DESC
                        """,
                        [tname] + params,
                    ).fetchall()
                ]
                if not work_rows:
                    continue
                wids = [r["id"] for r in work_rows]
                ph = ",".join("?" for _ in wids)

                top_authors = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT a.id AS author_id, a.display_name AS author_name,
                               COUNT(DISTINCT wa.work_id) AS works_count,
                               SUM(w.cited_by_count) AS total_citations
                        FROM work_authorships wa
                        JOIN authors a ON wa.author_id = a.id
                        JOIN works w ON wa.work_id = w.id
                        WHERE wa.work_id IN ({ph})
                        GROUP BY a.id
                        ORDER BY works_count DESC, total_citations DESC
                        LIMIT 8
                        """,
                        wids,
                    ).fetchall()
                ]
                top_insts = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT i.display_name AS institution_name, i.country_code,
                               COUNT(DISTINCT wi.work_id) AS works_count
                        FROM work_institutions wi
                        JOIN institutions i ON wi.institution_id = i.id
                        WHERE wi.work_id IN ({ph})
                        GROUP BY i.id
                        ORDER BY works_count DESC
                        LIMIT 8
                        """,
                        wids,
                    ).fetchall()
                ]
                related_journals = [
                    dict(r)
                    for r in conn.execute(
                        f"""
                        SELECT s.display_name AS journal_name, COUNT(DISTINCT w.id) AS works_count
                        FROM works w
                        JOIN sources s ON w.primary_source_id = s.id
                        WHERE w.id IN ({ph})
                        GROUP BY s.id
                        ORDER BY works_count DESC
                        LIMIT 8
                        """,
                        wids,
                    ).fetchall()
                ]

                meta = candidate_meta[tname]
                plans.append(
                    {
                        "topic_name": tname,
                        "field_name": work_rows[0].get("field_name") or "Unknown",
                        "subfield_name": work_rows[0].get("subfield_name") or "Unknown",
                        "total_works": meta["total_works"],
                        "work_growth_rate": meta["work_growth_rate"],
                        "emerging_score": meta["emerging_score"],
                        "hot_papers": pd.DataFrame(work_rows[:5]),
                        "key_authors": pd.DataFrame(top_authors),
                        "key_institutions": pd.DataFrame(top_insts),
                        "related_journals": pd.DataFrame(related_journals),
                    }
                )
        return plans

    # ------------------------------------------------------------------
    # 4-17. Author & Institution Discovery (Invited Reviews / Guest Editors)
    # ------------------------------------------------------------------
    def discover_authors_and_institutions(
        self,
        topic_or_keyword: str,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
        recent_years: int = 3,
        min_works: int = 1,
    ) -> dict[str, pd.DataFrame]:
        current_year = datetime.now(timezone.utc).year
        recent_cutoff = current_year - recent_years

        clauses = ["1=1"]
        params: list[Any] = []
        if topic_or_keyword.strip():
            like = f"%{topic_or_keyword.strip()}%"
            clauses.append(
                "(w.title LIKE ? OR w.abstract_text LIKE ? OR t.display_name LIKE ?)"
            )
            params.extend([like, like, like])
        if year_start is not None:
            clauses.append("w.publication_year >= ?")
            params.append(int(year_start))
        if year_end is not None:
            clauses.append("w.publication_year <= ?")
            params.append(int(year_end))
        where_sql = " AND ".join(clauses)

        with db_session(self.db_path) as conn:
            work_ids = [
                r[0]
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT w.id
                    FROM works w
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE {where_sql}
                    """,
                    params,
                ).fetchall()
            ]
            if not work_ids:
                return {"authors": pd.DataFrame(), "institutions": pd.DataFrame()}

            ph = ",".join("?" for _ in work_ids)

            author_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT a.id AS author_id,
                           a.display_name AS author_name,
                           a.orcid,
                           COUNT(DISTINCT wa.work_id) AS works_count,
                           SUM(w.cited_by_count) AS total_citations,
                           SUM(CASE WHEN w.publication_year >= ? THEN 1 ELSE 0 END) AS recent_works,
                           MAX(w.publication_year) AS latest_year,
                           GROUP_CONCAT(DISTINCT i.display_name) AS affiliations,
                           GROUP_CONCAT(DISTINCT t.display_name) AS primary_topics
                    FROM work_authorships wa
                    JOIN authors a ON wa.author_id = a.id
                    JOIN works w ON wa.work_id = w.id
                    LEFT JOIN work_institutions wi ON wi.work_id = w.id AND wi.author_id = a.id
                    LEFT JOIN institutions i ON wi.institution_id = i.id
                    LEFT JOIN topics t ON w.primary_topic_id = t.id
                    WHERE wa.work_id IN ({ph})
                    GROUP BY a.id
                    HAVING COUNT(DISTINCT wa.work_id) >= ?
                    ORDER BY recent_works DESC, total_citations DESC, works_count DESC
                    LIMIT 100
                    """,
                    [recent_cutoff] + work_ids + [int(min_works)],
                ).fetchall()
            ]

            inst_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.id AS institution_id,
                           i.display_name AS institution_name,
                           i.country_code,
                           COUNT(DISTINCT wi.work_id) AS works_count,
                           SUM(w.cited_by_count) AS total_citations,
                           SUM(CASE WHEN w.publication_year >= ? THEN 1 ELSE 0 END) AS recent_works,
                           COUNT(DISTINCT wi.author_id) AS active_researchers
                    FROM work_institutions wi
                    JOIN institutions i ON wi.institution_id = i.id
                    JOIN works w ON wi.work_id = w.id
                    WHERE wi.work_id IN ({ph})
                    GROUP BY i.id
                    HAVING COUNT(DISTINCT wi.work_id) >= ?
                    ORDER BY recent_works DESC, works_count DESC, total_citations DESC
                    LIMIT 100
                    """,
                    [recent_cutoff] + work_ids + [int(min_works)],
                ).fetchall()
            ]

        return {
            "authors": pd.DataFrame(author_rows),
            "institutions": pd.DataFrame(inst_rows),
        }

    # ------------------------------------------------------------------
    # 4-18. Research Alert (Watchlist + Citation Growth & New Works Digest)
    # ------------------------------------------------------------------
    def get_alert_watchlist(self) -> dict[str, pd.DataFrame]:
        with db_session(self.db_path) as conn:
            kws = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, keyword, category, alert_enabled, last_checked_at, created_at FROM keyword_registry ORDER BY id DESC"
                ).fetchall()
            ]
            js = [
                dict(r)
                for r in conn.execute(
                    "SELECT source_id, display_name, issn_l, role, group_name, added_at FROM journal_registry ORDER BY role, display_name"
                ).fetchall()
            ]
        return {"keywords": pd.DataFrame(kws), "journals": pd.DataFrame(js)}

    def get_alert_digest(self) -> dict[str, pd.DataFrame]:
        """Summarize newly acquired works and measured citation increases between snapshots."""
        with db_session(self.db_path) as conn:
            newest_works = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT w.id, w.title, w.publication_year, w.cited_by_count, w.fwci,
                           s.display_name AS journal_name, w.fetched_at
                    FROM works w
                    LEFT JOIN sources s ON w.primary_source_id = s.id
                    ORDER BY w.fetched_at DESC, w.publication_year DESC
                    LIMIT 30
                    """
                ).fetchall()
            ]

            # Works with >= 2 distinct citation snapshots showing positive citation growth
            citation_movers = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT cs.work_id, w.title, w.publication_year,
                           MIN(cs.snapshot_date) AS first_snapshot,
                           MAX(cs.snapshot_date) AS latest_snapshot,
                           MIN(cs.cited_by_count) AS min_cites,
                           MAX(cs.cited_by_count) AS max_cites,
                           (MAX(cs.cited_by_count) - MIN(cs.cited_by_count)) AS citation_gain
                    FROM citation_snapshots cs
                    JOIN works w ON cs.work_id = w.id
                    GROUP BY cs.work_id
                    HAVING COUNT(DISTINCT cs.snapshot_date) >= 2
                       AND (MAX(cs.cited_by_count) - MIN(cs.cited_by_count)) > 0
                    ORDER BY citation_gain DESC
                    LIMIT 30
                    """
                ).fetchall()
            ]

        return {
            "newest_works": pd.DataFrame(newest_works),
            "citation_movers": pd.DataFrame(citation_movers),
        }

    # ------------------------------------------------------------------
    # 4-19. Journal Strategy Report Bundle
    # ------------------------------------------------------------------
    def compile_journal_strategy_bundle(
        self,
        target_source_id: str,
        competitor_source_ids: Optional[list[str]] = None,
        year_start: Optional[int] = None,
        year_end: Optional[int] = None,
    ) -> dict[str, Any]:
        journal_analysis = self.journal_analyzer.analyze_journal(
            target_source_id, year_start=year_start, year_end=year_end
        )
        comp_ids = [target_source_id] + [
            cid for cid in (competitor_source_ids or []) if cid != target_source_id
        ]
        benchmark = self.journal_analyzer.benchmark_journals(
            comp_ids, year_start=year_start, year_end=year_end
        )
        hot_papers = self.research_analyzer.find_hot_papers(
            LocalFilter(source_id=target_source_id, year_start=year_start, year_end=year_end)
        )
        emerging = self.research_analyzer.detect_emerging_topics(
            LocalFilter(year_start=year_start, year_end=year_end), min_total_works=2
        )
        gaps = self.find_research_gaps(
            target_source_id=target_source_id,
            competitor_source_ids=competitor_source_ids,
            year_start=year_start,
            year_end=year_end,
            min_global_works=2,
        )
        return {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "period": f"{year_start or 'All'}–{year_end or 'All'}",
            "journal_analysis": journal_analysis,
            "benchmark": benchmark,
            "hot_papers": hot_papers,
            "emerging": emerging,
            "gaps": gaps,
        }
