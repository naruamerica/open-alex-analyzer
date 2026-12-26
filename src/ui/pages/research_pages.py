"""02. Research Intelligence pages (Phase 4): Hot Papers, Trend Detector, Emerging Topics, Topic Analysis."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from src.analytics.research import ResearchIntelligenceAnalyzer
from src.config.i18n import t
from src.config.theme import BLUE_ACCENT, NAVY_PRIMARY, PLOTLY_COLORS
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_local_filter_bar,
    render_metric_definitions,
    render_page_header,
    render_scope_banner,
)


# ==============================================================================
# 4-6. Hot Paper Finder
# ==============================================================================
def render_hot_paper_finder(analyzer: ResearchIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Hot Paper Finder",
        subtitle=(
            "総被引用数だけでなく出版後の経過期間・被引用速度・OpenAlex正規化パーセンタイルから注目論文を抽出"
            if lang == "ja"
            else "Discover All-time, Recent, and Emerging Hot Papers using citation velocity and normalized percentiles"
        ),
        badge="Phase 4",
    )

    flt = render_local_filter_bar("hot", lang)

    c1, c2 = st.columns(2)
    with c1:
        recent_win = st.slider(
            "Recent Hot Papers 対象期間（直近N年）" if lang == "ja" else "Recent Window (Years)",
            1,
            10,
            3,
        )
    with c2:
        emerging_win = st.slider(
            "Emerging Hot Papers 対象期間（直近N年）" if lang == "ja" else "Emerging Window (Years)",
            1,
            5,
            2,
        )

    res = analyzer.find_hot_papers(
        flt, recent_years_window=recent_win, emerging_years_window=emerging_win
    )
    all_df = res["all_works"]
    render_scope_banner(flt, len(all_df), lang)

    if all_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    if not res["has_12m_snapshots"]:
        st.info(
            (
                "直近12か月の被引用数について: 定期スナップショット（`citation_snapshots`）の蓄積期間が12か月未満のため、"
                "`measured_last_12m_citations` は未計測（空欄）とし、推定値を実測値として表示していません。"
                "代わりに OpenAlex `counts_by_year` の最新暦年被引用数（`latest_calendar_year_citations`）を併記しています。"
            )
            if lang == "ja"
            else (
                "Last 12-Month Citations Note: Because periodic `citation_snapshots` do not yet span 12 months, "
                "`measured_last_12m_citations` is left blank rather than displaying an estimated value as measured. "
                "The latest calendar-year citation count from OpenAlex `counts_by_year` is provided alongside."
            )
        )

    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("All-time 対象論文", f"{len(res['all_time']):,}")
    with k2:
        render_kpi_card(f"Recent (直近{recent_win}年)", f"{len(res['recent']):,}")
    with k3:
        render_kpi_card(f"Emerging (直近{emerging_win}年/急増)", f"{len(res['emerging']):,}")

    st.markdown("<br>", unsafe_allow_html=True)

    cols = [
        "title", "authors", "journal_name", "publication_year", "doi",
        "cited_by_count", "measured_last_12m_citations",
        "latest_calendar_year", "latest_calendar_year_citations",
        "elapsed_months", "citation_velocity_per_year",
        "citation_percentile", "fwci", "oa_status",
    ]

    t1, t2, t3 = st.tabs(
        [
            "1. All-time Hot Papers",
            "2. Recent Hot Papers",
            "3. Emerging Hot Papers",
        ]
    )
    with t1:
        df1 = res["all_time"][cols]
        st.dataframe(df1, use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(df1, "hot_papers_all_time", "AllTimeHot", lang, "hp_all")
    with t2:
        if res["recent"].empty:
            st.warning("直近期間の論文がありません。" if lang == "ja" else "No papers in recent window.")
        else:
            df2 = res["recent"][cols]
            st.dataframe(df2, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df2, "hot_papers_recent", "RecentHot", lang, "hp_rec")
    with t3:
        if res["emerging"].empty:
            st.warning("新興注目論文の条件に一致する論文がありません。" if lang == "ja" else "No emerging hot papers found.")
        else:
            df3 = res["emerging"][cols]
            st.dataframe(df3, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df3, "hot_papers_emerging", "EmergingHot", lang, "hp_em")

    render_metric_definitions(lang)


# ==============================================================================
# 4-7. Research Trend Detector
# ==============================================================================
def render_research_trend_detector(analyzer: ResearchIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Research Trend Detector",
        subtitle=(
            "Keyword Frequency / TF-IDF / NMF / LDA / Burst Detection / Topic Evolution による研究動向分析"
            if lang == "ja"
            else "Analyze research trends via Keyword Frequency, TF-IDF, NMF, LDA, Burst Detection, and Topic Evolution"
        ),
        badge="Phase 4",
    )

    flt = render_local_filter_bar("trend", lang)

    c1, c2, c3 = st.columns([2, 1, 1])
    with c1:
        method = st.selectbox(
            "分析手法 / Analysis Method",
            options=[
                "Keyword Frequency",
                "TF-IDF",
                "NMF",
                "LDA",
                "Burst Detection",
                "Topic Evolution",
            ],
        )
    with c2:
        n_topics = st.slider("トピック数 (NMF/LDA) / Topics", 2, 12, 5)
    with c3:
        top_n = st.slider("上位表示件数 / Top Terms", 5, 40, 20)

    res = analyzer.detect_research_trends(
        flt, method=method, n_topics=n_topics, top_n_terms=top_n
    )
    render_scope_banner(flt, res["works_count"], lang)

    if res["works_count"] == 0:
        st.info(t("no_data_yet", lang=lang))
        return

    yr_min, yr_max = res["year_range"]
    st.caption(
        f"分析メタ情報 — 対象論文数: **{res['works_count']:,} 件** | "
        f"対象期間: **{yr_min or 'N/A'}–{yr_max or 'N/A'}** | "
        f"適用手法: **{res['method']}**"
    )

    # Yearly volume & citations
    if not res["yearly"].empty:
        col_l, col_r = st.columns(2)
        with col_l:
            fig_w = px.bar(
                res["yearly"],
                x="publication_year",
                y="works_count",
                color_discrete_sequence=[NAVY_PRIMARY],
                labels={"publication_year": "Year", "works_count": "Works"},
                title="年別論文数 / Yearly Works",
            )
            fig_w.update_layout(height=300, margin=dict(l=10, r=10, t=35, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_w, use_container_width=True)
        with col_r:
            fig_c = px.line(
                res["yearly"],
                x="publication_year",
                y="total_citations",
                markers=True,
                color_discrete_sequence=[BLUE_ACCENT],
                labels={"publication_year": "Year", "total_citations": "Citations"},
                title="年別被引用数 / Yearly Citations",
            )
            fig_c.update_layout(height=300, margin=dict(l=10, r=10, t=35, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_c, use_container_width=True)

    st.divider()
    st.subheader(f"分析結果: {method}")

    if res.get("model_note"):
        st.warning(res["model_note"])

    if method == "Keyword Frequency":
        df = res["keyword_freq"]
        if not df.empty:
            fig = px.bar(
                df.sort_values("work_count", ascending=True),
                x="work_count",
                y="keyword",
                orientation="h",
                color_discrete_sequence=[NAVY_PRIMARY],
            )
            fig.update_layout(height=max(320, 22 * len(df)), margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df, "keyword_frequency", "Keywords", lang, "tr_kw")
    elif method == "TF-IDF":
        df = res["tfidf_terms"]
        if not df.empty:
            fig = px.bar(
                df.sort_values("mean_tfidf", ascending=True),
                x="mean_tfidf",
                y="term",
                orientation="h",
                color_discrete_sequence=[BLUE_ACCENT],
            )
            fig.update_layout(height=max(320, 22 * len(df)), margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df, "tfidf_terms", "TFIDF", lang, "tr_tfidf")
    elif method in ("NMF", "LDA"):
        df = res["model_topics"]
        if not df.empty:
            st.dataframe(df, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df, f"{method.lower()}_topics", method, lang, "tr_mod")
    elif method == "Burst Detection":
        df = res["burst_keywords"]
        if df.empty:
            st.info("急増キーワードを検出するには複数年にわたるデータが必要です。" if lang == "ja" else "Multi-year data is required for burst detection.")
        else:
            fig = px.bar(
                df.head(15).sort_values("burst_ratio", ascending=True),
                x="burst_ratio",
                y="keyword",
                orientation="h",
                color_discrete_sequence=[BLUE_ACCENT],
                labels={"burst_ratio": "Burst Growth Ratio"},
            )
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(df, "burst_keywords", "Burst", lang, "tr_burst")
    elif method == "Topic Evolution":
        evo = res["topic_evolution"]
        if evo.empty:
            st.info("Topic 変遷データがありません。" if lang == "ja" else "No topic evolution data.")
        else:
            top_topics = evo.groupby("primary_topic")["works_count"].sum().nlargest(8).index.tolist()
            sub = evo[evo["primary_topic"].isin(top_topics)]
            fig = px.area(
                sub,
                x="publication_year",
                y="works_count",
                color="primary_topic",
                color_discrete_sequence=PLOTLY_COLORS,
            )
            fig.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(evo, use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-8. Emerging Research Topics
# ==============================================================================
def render_emerging_research_topics(analyzer: ResearchIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Emerging Research Topics",
        subtitle=(
            "論文数増加率・被引用増分・研究者／研究機関／国際共同研究の拡大・継続性から新興テーマを抽出"
            if lang == "ja"
            else "Identify emerging topics by publication growth rate, actor expansion, international collaboration, and continuity"
        ),
        badge="Phase 4",
    )

    flt = render_local_filter_bar("em_topic", lang)
    min_works = st.slider("最小対象論文数 / Minimum Works per Topic", 1, 20, 2)

    res = analyzer.detect_emerging_topics(flt, min_total_works=min_works)
    df = res["topics"]

    if res.get("insufficient_years"):
        st.warning(
            "新興研究テーマの成長率評価には、2か年以上の出版年データが必要です。"
            if lang == "ja"
            else "At least two publication years are required to evaluate topic growth."
        )
        return

    if df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    p_early, p_late = res["period_split"]
    st.info(
        (
            f"評価期間比較: **前期 ({p_early})** vs **後期 ({p_late})**  \n"
            "`emerging_score` = `work_growth_rate × 2.0` + 研究者増加(+1.0) + 機関増加(+1.0) + "
            "国際共著増加(+0.5) + 被引用増加(+0.5) + `continuity_ratio × 1.5`"
        )
        if lang == "ja"
        else (
            f"Period Comparison: **Early ({p_early})** vs **Late ({p_late})**  \n"
            "`emerging_score` = `work_growth_rate × 2.0` + author growth (+1.0) + institution growth (+1.0) + "
            "intl collab growth (+0.5) + citation growth (+0.5) + `continuity_ratio × 1.5`"
        )
    )

    fig = px.scatter(
        df.head(30),
        x="work_growth_rate",
        y="emerging_score",
        size="total_works",
        color="field_name",
        hover_name="topic_name",
        color_discrete_sequence=PLOTLY_COLORS,
        labels={"work_growth_rate": "Publication Growth Rate", "emerging_score": "Emerging Score"},
    )
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(df, "emerging_research_topics", "EmergingTopics", lang, "em_tp")
    render_metric_definitions(lang)


# ==============================================================================
# Topic Analysis
# ==============================================================================
def render_topic_analysis(analyzer: ResearchIntelligenceAnalyzer, lang: str) -> None:
    render_page_header(
        "Topic Analysis",
        subtitle=(
            "OpenAlex 階層分類（Domain → Field → Subfield → Topic）に基づく研究領域別の規模・被引用・FWCI・OA分析"
            if lang == "ja"
            else "Hierarchical OpenAlex classification (Domain → Field → Subfield → Topic) volume, citations, FWCI, and OA analysis"
        ),
        badge="Phase 4",
    )

    flt = render_local_filter_bar("ta", lang)
    level = st.radio(
        "分類階層 / Taxonomy Level",
        options=["domain", "field", "subfield", "topic"],
        format_func=lambda x: x.capitalize(),
        index=3,
        horizontal=True,
    )

    df = analyzer.get_topic_analysis(flt, level=level)
    if df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    fig = px.bar(
        df.head(20).sort_values("works_count", ascending=True),
        x="works_count",
        y="category_name",
        orientation="h",
        color="avg_openalex_fwci",
        color_continuous_scale="Blues",
        labels={"works_count": "Works", "category_name": level.capitalize(), "avg_openalex_fwci": "Avg FWCI"},
    )
    fig.update_layout(height=max(340, 24 * min(20, len(df))), margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(df, f"topic_analysis_{level}", level.capitalize(), lang, "ta_tbl")
    render_metric_definitions(lang)
