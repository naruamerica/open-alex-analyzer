"""04. Editorial Intelligence pages (Phase 6): Gap Finder, Special Issue, Discovery, Alert, Strategy Report."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import plotly.express as px
import streamlit as st

from src.analytics.editorial import EditorialIntelligenceAnalyzer
from src.analytics.journal import JournalAnalyzer
from src.config.i18n import t
from src.config.theme import BLUE_ACCENT, NAVY_PRIMARY
from src.database.repository import ResearchRepository, utc_now_iso
from src.datasource.base import SearchQuery
from src.datasource.openalex_client import OpenAlexClient
from src.datasource.openalex_parser import parse_openalex_works
from src.export.pdf_report import (
    build_journal_strategy_excel,
    build_journal_strategy_pdf,
)
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_local_filter_bar,
    render_metric_definitions,
    render_page_header,
)


# ==============================================================================
# 4-15. Research Gap Finder
# ==============================================================================
def render_research_gap_finder(
    analyzer: EditorialIntelligenceAnalyzer,
    journal_analyzer: JournalAnalyzer,
    lang: str,
) -> None:
    render_page_header(
        "Research Gap Finder",
        subtitle=(
            "データセット全体の研究動向・競合誌の掲載状況と自誌の掲載状況を比較し、企画候補領域を探索"
            if lang == "ja"
            else "Compare target journal coverage against field-wide and competitor trends to surface research gaps"
        ),
        badge="Phase 6",
    )

    journals_df = journal_analyzer.list_available_journals()
    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    label_to_id = {
        f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
        for _, r in journals_df.iterrows()
    }
    labels = list(label_to_id.keys())
    own_ids = set(journals_df[journals_df["registry_role"] == "own"]["source_id"].tolist()) if "registry_role" in journals_df.columns else set()
    comp_ids = set(journals_df[journals_df["registry_role"] == "competitor"]["source_id"].tolist()) if "registry_role" in journals_df.columns else set()
    default_tgt_idx = next((i for i, l in enumerate(labels) if label_to_id[l] in own_ids), 0)

    c1, c2 = st.columns(2)
    with c1:
        target_lbl = st.selectbox("対象ジャーナル（自誌） / Target Journal", options=labels, index=default_tgt_idx, key="gap_tgt")
    with c2:
        comp_options = [lbl for lbl in labels if lbl != target_lbl]
        default_comps = [lbl for lbl in comp_options if label_to_id[lbl] in comp_ids] or comp_options[: min(4, len(comp_options))]
        comp_lbls = st.multiselect(
            "競合ジャーナル（比較対象） / Competitor Journals",
            options=comp_options,
            default=default_comps,
            key="gap_comp",
        )

    c3, c4, c5 = st.columns(3)
    with c3:
        y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2020, key="gap_ys")
    with c4:
        y_end = st.number_input("終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="gap_ye")
    with c5:
        min_w = st.slider("最小全体論文数 / Min Dataset Works", 1, 20, 2, key="gap_min")

    res = analyzer.find_research_gaps(
        target_source_id=label_to_id[target_lbl],
        competitor_source_ids=[label_to_id[l] for l in comp_lbls],
        year_start=int(y_start),
        year_end=int(y_end),
        min_global_works=int(min_w),
    )

    st.info(
        (
            "見方ガイド: **「企画候補（提案）」** は競合誌に多く掲載されているのに自誌では少ない／未掲載のテーマを自動抽出したものです。"
            "**「実測データ」** では、全テーマについて「自誌の得意領域」と「競合誌にリードされている領域」をポジションマップで俯瞰できます。"
        )
        if lang == "ja"
        else (
            "Guide: 'Editorial Candidates' highlights uncovered or under-represented themes vs. competitors. "
            "'Observed Facts' maps all topics by target vs. competitor volume."
        )
    )

    t_sugg, t_facts = st.tabs(
        [
            "企画候補（提案） / Editorial Candidates",
            "実測データ（全体・自誌・競合比較） / Observed Facts",
        ]
    )

    with t_sugg:
        sugg_df = res["suggestions_df"]
        if sugg_df.empty:
            st.info(
                "現在の条件では明確な未カバー領域は検出されませんでした。"
                if lang == "ja"
                else "No major research gaps detected under current filters."
            )
        else:
            # Build clear Japanese labels & rationales
            def _ja_type(p: str) -> str:
                if "Uncovered" in p:
                    return "最優先（自誌0件・競合あり）"
                if "Under-represented" in p:
                    return "強化候補（競合優位）"
                return "成長注目（急成長ニッチ）"

            def _ja_reason(row) -> str:
                t_c = int(row["target_journal_works"])
                c_c = int(row["competitor_works"])
                g_c = int(row["dataset_total_works"])
                if t_c == 0:
                    return f"競合誌では {c_c} 本掲載（全体 {g_c} 本）されていますが、自誌は 0 本（未カバー）です。"
                if c_c > t_c:
                    return f"競合誌が {c_c} 本に対し自誌は {t_c} 本で、競合誌に {c_c - t_c} 本リードされています。"
                return f"全体 {g_c} 本の成長領域ですが、自誌シェアが低いため特集候補です。"

            view_sugg = sugg_df.copy()
            view_sugg["企画タイプ"] = view_sugg["suggested_priority"].apply(_ja_type)
            view_sugg["提案理由（データ根拠）"] = view_sugg.apply(_ja_reason, axis=1)
            view_sugg["ギャップ差（競合−自誌）"] = (
                view_sugg["competitor_works"] - view_sugg["target_journal_works"]
            )

            # KPI summary cards
            uncovered_cnt = int((view_sugg["target_journal_works"] == 0).sum())
            underrep_cnt = int(
                ((view_sugg["target_journal_works"] > 0) & (view_sugg["competitor_works"] > view_sugg["target_journal_works"])).sum()
            )
            niche_cnt = max(0, len(view_sugg) - uncovered_cnt - underrep_cnt)

            k1, k2, k3 = st.columns(3)
            with k1:
                render_kpi_card("最優先：自誌未掲載（0件）", f"{uncovered_cnt:,} テーマ", "競合誌には掲載あり")
            with k2:
                render_kpi_card("強化候補：競合優位", f"{underrep_cnt:,} テーマ", "競合誌の方が掲載数が多い")
            with k3:
                render_kpi_card("成長注目：急成長ニッチ", f"{niche_cnt:,} テーマ", "今後伸びる可能性が高い領域")

            st.markdown("<br>", unsafe_allow_html=True)

            # Visual grouped horizontal bar chart: Target vs Competitor for top 15 gap candidates
            st.subheader(
                "企画候補 上位15テーマ：なぜ候補なのか？（自誌 vs 競合誌の掲載数比較）"
                if lang == "ja"
                else "Top 15 Editorial Candidates: Target vs. Competitor Works"
            )
            top15 = view_sugg.sort_values(
                ["ギャップ差（競合−自誌）", "dataset_total_works"], ascending=[False, False]
            ).head(15)
            melted = top15.melt(
                id_vars=["topic_name"],
                value_vars=["target_journal_works", "competitor_works"],
                var_name="series",
                value_name="works",
            )
            melted["series"] = melted["series"].map(
                {
                    "target_journal_works": "自誌（対象ジャーナル）",
                    "competitor_works": "競合誌（合計）",
                }
            )
            order_topics = top15["topic_name"].tolist()[::-1]
            fig_gap = px.bar(
                melted,
                x="works",
                y="topic_name",
                color="series",
                barmode="group",
                orientation="h",
                text="works",
                category_orders={"topic_name": order_topics},
                color_discrete_map={
                    "自誌（対象ジャーナル）": NAVY_PRIMARY,
                    "競合誌（合計）": "#EA580C",
                },
                labels={"works": "掲載論文数 / Works", "topic_name": "研究テーマ", "series": ""},
            )
            fig_gap.update_layout(
                height=max(400, 32 * len(top15)),
                margin=dict(l=10, r=20, t=20, b=10),
                plot_bgcolor="#FFFFFF",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            )
            st.plotly_chart(fig_gap, use_container_width=True)

            # Readable Japanese table
            st.subheader("企画候補の詳細一覧（根拠付き）" if lang == "ja" else "Detailed Editorial Candidates")
            disp_cols = {
                "topic_name": "研究テーマ",
                "field_name": "分野",
                "企画タイプ": "企画タイプ",
                "提案理由（データ根拠）": "提案理由（データ根拠）",
                "target_journal_works": "自誌掲載数",
                "competitor_works": "競合誌掲載数",
                "dataset_total_works": "全体論文数",
                "emerging_score": "成長スコア",
            }
            display_sugg = view_sugg[list(disp_cols.keys())].rename(columns=disp_cols)
            st.dataframe(display_sugg, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(display_sugg, "editorial_gap_candidates", "GapCandidates", lang, "gap_s")

    with t_facts:
        facts_df = res["facts_df"]
        if not facts_df.empty:
            f_view = facts_df.copy()
            f_view["diff_own_minus_comp"] = f_view["target_journal_works"] - f_view["competitor_works"]

            def _pos_label(r) -> str:
                if r["target_journal_works"] == 0 and r["competitor_works"] > 0:
                    return "自誌未掲載（競合のみ）"
                if r["target_journal_works"] > r["competitor_works"]:
                    return "自誌の得意領域（自誌 > 競合）"
                if r["competitor_works"] > r["target_journal_works"]:
                    return "競合優位・ギャップ領域（競合 > 自誌）"
                return "拮抗（同数）"

            f_view["ポジション"] = f_view.apply(_pos_label, axis=1)

            # 1. Quadrant Position Map with diagonal parity line
            st.subheader(
                "1. 研究テーマ別ポジションマップ（左上＝自誌の強み ／ 右下＝競合優位・企画ギャップ）"
                if lang == "ja"
                else "1. Topic Position Map (Upper-Left = Target Strength / Lower-Right = Competitor Gap)"
            )
            top_map = f_view.head(50)
            max_axis = max(
                int(top_map["competitor_works"].max()),
                int(top_map["target_journal_works"].max()),
                5,
            )
            fig_map = px.scatter(
                top_map,
                x="competitor_works",
                y="target_journal_works",
                size="dataset_total_works",
                color="ポジション",
                symbol="ポジション",
                hover_name="topic_name",
                hover_data={
                    "target_journal_works": True,
                    "competitor_works": True,
                    "dataset_total_works": True,
                    "field_name": True,
                },
                color_discrete_map={
                    "自誌の得意領域（自誌 > 競合）": "#1D4ED8",
                    "競合優位・ギャップ領域（競合 > 自誌）": "#F59E0B",
                    "自誌未掲載（競合のみ）": "#DC2626",
                    "拮抗（同数）": "#10B981",
                },
                symbol_map={
                    "自誌の得意領域（自誌 > 競合）": "circle",
                    "競合優位・ギャップ領域（競合 > 自誌）": "diamond",
                    "自誌未掲載（競合のみ）": "square",
                    "拮抗（同数）": "triangle-up",
                },
                labels={
                    "competitor_works": "競合誌の掲載論文数 →",
                    "target_journal_works": "自誌の掲載論文数 ↑",
                },
            )
            fig_map.update_traces(marker=dict(line=dict(width=1.2, color="#FFFFFF"), opacity=0.9))
            # Diagonal parity line (y = x)
            fig_map.add_shape(
                type="line",
                x0=0,
                y0=0,
                x1=max_axis,
                y1=max_axis,
                line=dict(color="#94A3B8", width=1.5, dash="dash"),
            )
            fig_map.update_layout(
                height=420,
                margin=dict(l=10, r=10, t=20, b=10),
                plot_bgcolor="#FFFFFF",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            )
            st.plotly_chart(fig_map, use_container_width=True)

            # 2. Side-by-side: Own Strengths Top 10 vs Competitor-Led Top 10
            st.subheader(
                "2. 自誌の強み Top 10 vs 競合誌にリードされている領域 Top 10"
                if lang == "ja"
                else "2. Target Strengths Top 10 vs. Competitor-Led Topics Top 10"
            )
            cl, cr = st.columns(2)
            with cl:
                own_strong = f_view[f_view["diff_own_minus_comp"] > 0].sort_values(
                    "diff_own_minus_comp", ascending=False
                ).head(10)
                if own_strong.empty:
                    st.caption("自誌が競合誌を上回るテーマがありません。")
                else:
                    fig_os = px.bar(
                        own_strong.sort_values("diff_own_minus_comp", ascending=True),
                        x="diff_own_minus_comp",
                        y="topic_name",
                        orientation="h",
                        text="diff_own_minus_comp",
                        color_discrete_sequence=[NAVY_PRIMARY],
                        labels={"diff_own_minus_comp": "自誌のリード件数（自誌−競合）", "topic_name": "Topic"},
                        title="自誌が強いテーマ（自誌 > 競合）",
                    )
                    fig_os.update_layout(height=340, margin=dict(l=10, r=10, t=35, b=10), plot_bgcolor="#FFFFFF")
                    st.plotly_chart(fig_os, use_container_width=True)
            with cr:
                comp_strong = f_view[f_view["diff_own_minus_comp"] < 0].copy()
                comp_strong["comp_lead"] = -comp_strong["diff_own_minus_comp"]
                comp_strong = comp_strong.sort_values("comp_lead", ascending=False).head(10)
                if comp_strong.empty:
                    st.caption("競合誌が自誌を上回るテーマがありません。")
                else:
                    fig_cs = px.bar(
                        comp_strong.sort_values("comp_lead", ascending=True),
                        x="comp_lead",
                        y="topic_name",
                        orientation="h",
                        text="comp_lead",
                        color_discrete_sequence=["#EA580C"],
                        labels={"comp_lead": "競合のリード件数（競合−自誌）", "topic_name": "Topic"},
                        title="競合誌が強いテーマ（競合 > 自誌）",
                    )
                    fig_cs.update_layout(height=340, margin=dict(l=10, r=10, t=35, b=10), plot_bgcolor="#FFFFFF")
                    st.plotly_chart(fig_cs, use_container_width=True)

            # 3. Clean Japanese Fact Table
            st.subheader("3. 全テーマの実測データ一覧" if lang == "ja" else "3. Complete Observed Facts Table")
            fact_cols = {
                "topic_name": "研究テーマ",
                "field_name": "分野",
                "ポジション": "ポジション",
                "target_journal_works": "自誌掲載数",
                "target_share_pct": "自誌シェア(%)",
                "competitor_works": "競合誌掲載数",
                "competitor_share_pct": "競合シェア(%)",
                "dataset_total_works": "全体論文数",
                "work_growth_rate": "成長率",
            }
            display_facts = f_view[list(fact_cols.keys())].rename(columns=fact_cols)
            st.dataframe(display_facts, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(display_facts, "research_gap_facts", "ObservedFacts", lang, "gap_f")

    render_metric_definitions(lang)


# ==============================================================================
# 4-16. Special Issue Planner
# ==============================================================================
def render_special_issue_planner(analyzer: EditorialIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Special Issue Planner",
        subtitle=(
            "急成長・新興研究テーマをもとに特集企画候補と根拠データ（注目論文・主要研究者・機関・関連誌）を提示"
            if lang == "ja"
            else "Generate evidence-backed Special Issue candidates with hot papers, lead researchers, institutions, and journals"
        ),
        badge="Phase 6",
    )

    flt = render_local_filter_bar("si", lang)
    top_n = st.slider("候補テーマ数 / Candidate Themes", 2, 15, 6)

    plans = analyzer.plan_special_issues(flt, top_n_candidates=top_n)
    if not plans:
        st.info(t("no_data_yet", lang=lang))
        return

    summary_rows = [
        {
            "candidate_theme": p["topic_name"],
            "field": p["field_name"],
            "subfield": p["subfield_name"],
            "evidence_works": p["total_works"],
            "growth_rate": p["work_growth_rate"],
            "emerging_score": p["emerging_score"],
            "lead_authors": ", ".join(p["key_authors"]["author_name"].head(3).tolist()) if not p["key_authors"].empty else "",
        }
        for p in plans
    ]
    summary_df = pd.DataFrame(summary_rows)
    st.subheader("特集企画候補一覧 / Special Issue Candidates")
    st.dataframe(summary_df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(summary_df, "special_issue_candidates", "SpecialIssues", lang, "si_sum")

    st.divider()
    for idx, p in enumerate(plans, start=1):
        with st.expander(
            f"候補 #{idx}: {p['topic_name']}  ({p['field_name']} — {p['total_works']} works)",
            expanded=(idx == 1),
        ):
            t1, t2, t3, t4 = st.tabs(
                [
                    "根拠となる注目論文 / Hot Papers",
                    "主要研究者（Guest Editor候補） / Key Researchers",
                    "主要研究機関 / Key Institutions",
                    "関連ジャーナル / Related Journals",
                ]
            )
            with t1:
                st.dataframe(p["hot_papers"], use_container_width=True, hide_index=True)
            with t2:
                st.dataframe(p["key_authors"], use_container_width=True, hide_index=True)
            with t3:
                st.dataframe(p["key_institutions"], use_container_width=True, hide_index=True)
            with t4:
                st.dataframe(p["related_journals"], use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-17. Author & Institution Discovery
# ==============================================================================
def render_author_institution_discovery(analyzer: EditorialIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Author & Institution Discovery",
        subtitle=(
            "特定研究テーマの有力研究者・研究機関を直近の活動実績付きで抽出（招待総説・特別企画候補の探索）"
            if lang == "ja"
            else "Discover active researchers and institutions for invited reviews and editorial outreach"
        ),
        badge="Phase 6",
    )

    c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
    with c1:
        topic_kw = st.text_input(
            "研究テーマ・キーワード / Research Theme or Keyword",
            placeholder="e.g. immunotherapy, spatial transcriptomics, CRISPR",
            key="disc_kw",
        )
    with c2:
        y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2018, key="disc_ys")
    with c3:
        y_end = st.number_input("終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="disc_ye")
    with c4:
        min_w = st.number_input("最小論文数 / Min Works", 1, 50, 1, key="disc_min")

    res = analyzer.discover_authors_and_institutions(
        topic_or_keyword=topic_kw,
        year_start=int(y_start),
        year_end=int(y_end),
        min_works=int(min_w),
    )

    if res["authors"].empty and res["institutions"].empty:
        st.info(t("no_data_yet", lang=lang))
        return

    t1, t2 = st.tabs(
        [
            f"研究者候補 ({len(res['authors'])}) / Researcher Candidates",
            f"研究機関候補 ({len(res['institutions'])}) / Institution Candidates",
        ]
    )
    with t1:
        st.dataframe(res["authors"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["authors"], "discovered_authors", "Authors", lang, "disc_a")
    with t2:
        st.dataframe(res["institutions"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["institutions"], "discovered_institutions", "Institutions", lang, "disc_i")

    render_metric_definitions(lang)


# ==============================================================================
# 4-18. Research Alert
# ==============================================================================
def render_research_alert(
    analyzer: EditorialIntelligenceAnalyzer,
    client: OpenAlexClient,
    repo: ResearchRepository,
    lang: str,
) -> None:
    render_page_header(
        "Research Alert",
        subtitle=(
            "ウォッチ対象のキーワード・ジャーナルを管理し、OpenAlex から最新論文を取得して新着・被引用増分を検知"
            if lang == "ja"
            else "Manage keyword/journal watchlists, refresh from OpenAlex, and track new papers & citation movers"
        ),
        badge="Phase 6",
    )

    watch = analyzer.get_alert_watchlist()
    digest = analyzer.get_alert_digest()

    c1, c2 = st.columns([2, 1])
    with c1:
        with st.form("add_alert_kw"):
            a1, a2, a3 = st.columns([3, 2, 1])
            with a1:
                new_kw = st.text_input("新規アラートキーワード / New Alert Keyword", placeholder="e.g. liquid biopsy")
            with a2:
                new_cat = st.text_input("カテゴリ / Category", value="General")
            with a3:
                st.markdown("<br>", unsafe_allow_html=True)
                add_btn = st.form_submit_button("登録 / Add", use_container_width=True)
            if add_btn and new_kw.strip():
                repo.register_keyword(new_kw.strip(), category=new_cat.strip(), alert_enabled=True)
                st.success(f"Registered alert keyword: {new_kw.strip()}")
                st.rerun()

    with c2:
        st.markdown("<br>", unsafe_allow_html=True)
        run_now = st.button(
            "登録キーワードを今すぐ一括チェック / Refresh Watchlist Now",
            type="primary",
            use_container_width=True,
        )

    if run_now:
        kw_df = watch["keywords"]
        if kw_df.empty:
            st.warning("登録済みキーワードがありません。" if lang == "ja" else "No registered keywords to check.")
        else:
            current_yr = datetime.now(timezone.utc).year
            total_new = 0
            errors = []
            for _, row in kw_df.iterrows():
                kw = str(row["keyword"])
                started = utc_now_iso()
                q = SearchQuery(
                    keyword=kw,
                    year_start=current_yr - 1,
                    year_end=current_yr,
                    sort="publication_date:desc",
                    max_records=25,
                    per_page=25,
                )
                res = client.search_works(q, use_cache=False)
                repo.log_acquisition(
                    endpoint="works",
                    query_params=q.to_dict(),
                    status=res.status,
                    http_status=res.http_status,
                    fetched_count=res.fetched_count,
                    started_at=started,
                    credits_used=res.credits_used,
                    error_message=res.error_message,
                )
                if res.status == "success":
                    saved = repo.upsert_parsed_works(parse_openalex_works(res.works))
                    total_new += saved["works"]
                    repo.register_keyword(kw, alert_enabled=True)
                elif res.status == "error":
                    errors.append(f"{kw}: {res.error_message}")
            if errors:
                st.error("\n".join(errors))
            st.success(f"アラート更新完了: {total_new:,} 件の最新レコードを更新しました。" if lang == "ja" else f"Refreshed {total_new:,} works.")
            st.rerun()

    t1, t2, t3 = st.tabs(
        [
            "登録ウォッチリスト / Watchlist",
            "新着取得論文 / Newly Acquired Works",
            "被引用増加論文（スナップショット差分） / Citation Movers",
        ]
    )
    with t1:
        st.markdown("**Keywords**")
        st.dataframe(watch["keywords"], use_container_width=True, hide_index=True)
        st.markdown("**Registered Journals**")
        st.dataframe(watch["journals"], use_container_width=True, hide_index=True)
    with t2:
        st.dataframe(digest["newest_works"], use_container_width=True, hide_index=True)
    with t3:
        if digest["citation_movers"].empty:
            st.info(
                "2日以上のスナップショット比較で被引用増分が確認された論文はまだありません。定期的に更新を実行すると差分が蓄積されます。"
                if lang == "ja"
                else "No multi-date snapshot citation gains recorded yet. Periodic refreshes will accumulate deltas."
            )
        else:
            st.dataframe(digest["citation_movers"], use_container_width=True, hide_index=True)

    st.caption(
        "※ 将来のメール通知連携に向け、通知用ダイジェストは構造化データ（DataFrame）として生成される設計になっています。"
    )


# ==============================================================================
# 4-19. Journal Strategy Report (PDF + Excel)
# ==============================================================================
def render_journal_strategy_report(
    analyzer: EditorialIntelligenceAnalyzer,
    journal_analyzer: JournalAnalyzer,
    lang: str,
) -> None:
    render_page_header(
        "Journal Strategy Report",
        subtitle=(
            "ジャーナル単位の総合分析レポート（9項目）を生成し、PDF (ReportLab) および Excel (Openpyxl) で出力"
            if lang == "ja"
            else "Generate a 9-section comprehensive Journal Strategy Report in both PDF (ReportLab) and Excel (Openpyxl)"
        ),
        badge="Phase 6",
    )

    journals_df = journal_analyzer.list_available_journals()
    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    label_to_id = {
        f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
        for _, r in journals_df.iterrows()
    }
    labels = list(label_to_id.keys())
    own_ids = set(journals_df[journals_df["registry_role"] == "own"]["source_id"].tolist()) if "registry_role" in journals_df.columns else set()
    comp_ids = set(journals_df[journals_df["registry_role"] == "competitor"]["source_id"].tolist()) if "registry_role" in journals_df.columns else set()
    default_tgt_idx = next((i for i, l in enumerate(labels) if label_to_id[l] in own_ids), 0)

    c1, c2 = st.columns(2)
    with c1:
        target_lbl = st.selectbox("対象ジャーナル / Target Journal", options=labels, index=default_tgt_idx, key="rep_tgt")
    with c2:
        comp_opts = [l for l in labels if l != target_lbl]
        default_comps = [l for l in comp_opts if label_to_id[l] in comp_ids] or comp_opts[: min(3, len(comp_opts))]
        comp_lbls = st.multiselect(
            "比較競合ジャーナル / Competitor Journals",
            options=comp_opts,
            default=default_comps,
            key="rep_comp",
        )

    c3, c4 = st.columns(2)
    with c3:
        y_start = st.number_input("対象開始年 / Start Year", 1900, 2030, 2020, key="rep_ys")
    with c4:
        y_end = st.number_input("対象終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="rep_ye")

    if st.button("総合戦略レポートを生成 / Generate Strategy Report", type="primary"):
        with st.spinner("レポートを生成中..." if lang == "ja" else "Compiling strategy report..."):
            bundle = analyzer.compile_journal_strategy_bundle(
                target_source_id=label_to_id[target_lbl],
                competitor_source_ids=[label_to_id[l] for l in comp_lbls],
                year_start=int(y_start),
                year_end=int(y_end),
            )
            pdf_bytes = build_journal_strategy_pdf(bundle)
            xlsx_bytes = build_journal_strategy_excel(bundle)

        ja = bundle["journal_analysis"]
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi_card("対象論文数", f"{ja.get('works_count', 0):,}")
        with k2:
            render_kpi_card("平均被引用数", f"{ja.get('avg_citations', 0):.2f}")
        with k3:
            render_kpi_card("OA割合", f"{ja.get('oa_rate', 0):.1f}%")
        with k4:
            render_kpi_card("国際共著割合", f"{ja.get('intl_collab_rate', 0):.1f}%")

        st.markdown("<br>", unsafe_allow_html=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        d1, d2 = st.columns(2)
        with d1:
            st.download_button(
                "PDF レポートをダウンロード / Download PDF Report",
                data=pdf_bytes,
                file_name=f"journal_strategy_report_{ts}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )
        with d2:
            st.download_button(
                "Excel レポートをダウンロード / Download Excel Report",
                data=xlsx_bytes,
                file_name=f"journal_strategy_report_{ts}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

        st.success("PDF および Excel 総合戦略レポートの準備が完了しました。" if lang == "ja" else "PDF & Excel Strategy Reports ready.")

    render_metric_definitions(lang)
