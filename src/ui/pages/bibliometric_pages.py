"""03. Bibliometric Analysis pages (Phase 2): Author, Institution, Country, Citation Analysis."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from src.analytics.bibliometric import BibliometricAnalyzer
from src.analytics.metrics import counting_mode_explanation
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


def _check_empty_dataset(analyzer: BibliometricAnalyzer, flt, lang: str) -> int:
    works_df = analyzer.get_filtered_works_df(flt)
    count = len(works_df)
    render_scope_banner(flt, count, lang)
    if count == 0:
        st.info(t("no_data_yet", lang=lang))
    return count


# ==============================================================================
# 4-9. Author Analysis
# ==============================================================================
def render_author_analysis(analyzer: BibliometricAnalyzer, lang: str) -> None:
    render_page_header(
        "Author Analysis",
        subtitle=(
            "OpenAlex Author ID を基本識別子とし、同姓同名の誤統合を防いだ著者別研究活動分析"
            if lang == "ja"
            else "Author-level bibliometric analysis strictly disambiguated by OpenAlex Author ID"
        ),
        badge="Phase 2",
    )

    flt = render_local_filter_bar("author", lang)
    total_scope_works = _check_empty_dataset(analyzer, flt, lang)
    if total_scope_works == 0:
        return

    search_input = st.text_input(
        "著者名または OpenAlex Author ID で検索 / Search by Author Name or OpenAlex Author ID",
        placeholder="e.g. Yamada or A5023888391",
    )

    ranking_df = analyzer.search_authors(flt, name_or_id=search_input, limit=None)
    if ranking_df.empty:
        st.warning("条件に一致する著者が見つかりませんでした。" if lang == "ja" else "No matching authors found.")
        return

    st.subheader(
        f"著者一覧（対象論文 {total_scope_works:,} 件の全件集計・全 {len(ranking_df):,} 名／掲載数順）"
        if lang == "ja"
        else f"Author Ranking (All {total_scope_works:,} Works Aggregated — {len(ranking_df):,} Authors)"
    )
    st.dataframe(ranking_df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(ranking_df, "author_ranking_all", "Authors", lang, "auth_rank")

    st.divider()
    st.subheader(
        "個別著者の詳細プロファイル（初期表示：全件集計で最も多く掲載されていた著者）"
        if lang == "ja"
        else "Individual Author Profile (Default: Most Prolific Author Across All Filtered Works)"
    )

    sel_pool = ranking_df.head(500)
    options = [
        f"{row['author_name']}  ({row['author_id'].split('/')[-1]}) — {row['works_count']} works"
        for _, row in sel_pool.iterrows()
    ]
    selected_idx = st.selectbox(
        "分析対象の著者を選択（上位500名・他の著者は上の検索欄で絞り込み可）"
        if lang == "ja"
        else "Select author (top 500 shown; use search box above for others)",
        options=range(len(options)),
        format_func=lambda i: options[i],
    )
    selected_author_id = str(sel_pool.iloc[selected_idx]["author_id"])
    profile = analyzer.get_author_profile(selected_author_id, flt)

    if not profile or profile["works"].empty:
        st.info("詳細データがありません。" if lang == "ja" else "No detailed records available.")
        return

    auth = profile["author"]
    st.caption(
        f"OpenAlex Author ID: `{auth['id']}`"
        + (f"  |  ORCID: `{auth['orcid']}`" if auth.get("orcid") else "")
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "この著者の掲載論文数" if lang == "ja" else "Author's Works",
            f"{profile['dataset_works_count']:,}",
            subtext=f"全 {total_scope_works:,} 件中" if lang == "ja" else f"out of {total_scope_works:,} works",
        )
    with k2:
        render_kpi_card(
            "総被引用数" if lang == "ja" else "Total Citations",
            f"{profile['dataset_total_citations']:,}",
        )
    with k3:
        render_kpi_card(
            "h-index（データセット内）" if lang == "ja" else "Dataset h-index",
            str(profile["dataset_h_index"]),
            subtext="取得済み論文に基づく算出値" if lang == "ja" else "Computed on filtered works",
        )
    with k4:
        avg_c = (
            round(profile["dataset_total_citations"] / profile["dataset_works_count"], 2)
            if profile["dataset_works_count"]
            else 0.0
        )
        render_kpi_card("平均被引用数" if lang == "ja" else "Avg Citations", f"{avg_c:,.2f}")

    st.markdown("<br>", unsafe_allow_html=True)

    c_left, c_right = st.columns(2)
    with c_left:
        st.markdown("**年別論文数・被引用数 / Yearly Output & Citations**")
        if not profile["yearly"].empty:
            fig = px.bar(
                profile["yearly"],
                x="publication_year",
                y="works_count",
                text="works_count",
                color_discrete_sequence=[NAVY_PRIMARY],
                labels={"publication_year": "Year", "works_count": "Works"},
            )
            fig.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig, use_container_width=True)
    with c_right:
        st.markdown("**研究テーマの変遷（年×主要Topic） / Topic Evolution**")
        if not profile["topic_evolution"].empty:
            top_topic_names = (
                profile["topic_evolution"]
                .groupby("primary_topic")["works_count"]
                .sum()
                .nlargest(6)
                .index.tolist()
            )
            evo = profile["topic_evolution"][
                profile["topic_evolution"]["primary_topic"].isin(top_topic_names)
            ]
            fig_evo = px.bar(
                evo,
                x="publication_year",
                y="works_count",
                color="primary_topic",
                color_discrete_sequence=PLOTLY_COLORS,
                labels={"publication_year": "Year", "works_count": "Works", "primary_topic": "Topic"},
            )
            fig_evo.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_evo, use_container_width=True)
        else:
            st.caption("トピック情報が不足しています。" if lang == "ja" else "No topic metadata.")

    t1, t2, t3, t4 = st.tabs(
        [
            "論文一覧 / Works",
            "共著者 / Co-authors",
            "主要テーマ / Topics",
            "所属機関 / Affiliations",
        ]
    )
    with t1:
        st.dataframe(profile["works"], use_container_width=True, hide_index=True)
    with t2:
        if profile["coauthors"].empty:
            st.caption("共著者データなし" if lang == "ja" else "No co-authors recorded.")
        else:
            st.dataframe(profile["coauthors"], use_container_width=True, hide_index=True)
    with t3:
        st.dataframe(profile["topics"], use_container_width=True, hide_index=True)
    with t4:
        st.dataframe(profile["affiliations"], use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-10. Institution Analysis
# ==============================================================================
def render_institution_analysis(analyzer: BibliometricAnalyzer, lang: str) -> None:
    render_page_header(
        "Institution Analysis",
        subtitle=(
            "研究機関別の論文数・被引用数・主要研究者・共同研究機関・国際共同研究の分析"
            if lang == "ja"
            else "Institution-level output, citations, key researchers, partners, and international collaboration"
        ),
        badge="Phase 2",
    )

    flt = render_local_filter_bar("inst", lang)
    if _check_empty_dataset(analyzer, flt, lang) == 0:
        return

    col_a, col_b = st.columns([2, 1])
    with col_a:
        name_filter = st.text_input(
            "機関名で絞り込み / Filter by Institution Name",
            placeholder="e.g. University of Tokyo, Harvard, Karolinska",
        )
    with col_b:
        counting = st.radio(
            "カウント方式 / Counting Method",
            options=["full", "fractional"],
            format_func=lambda x: "Full Counting" if x == "full" else "Fractional Counting",
            horizontal=True,
        )

    st.caption(counting_mode_explanation(counting, lang))

    ranking_df = analyzer.get_institution_ranking(
        flt, counting=counting, name_filter=name_filter, limit=None
    )
    if ranking_df.empty:
        st.warning("条件に一致する研究機関が見つかりませんでした。" if lang == "ja" else "No matching institutions found.")
        return

    fig_top = px.bar(
        ranking_df.head(15).sort_values("works_count", ascending=True),
        x="works_count",
        y="institution_name",
        color="country_code",
        orientation="h",
        color_discrete_sequence=PLOTLY_COLORS,
        labels={"works_count": f"Works ({counting})", "institution_name": "Institution"},
    )
    fig_top.update_layout(height=420, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
    st.plotly_chart(fig_top, use_container_width=True)

    st.dataframe(ranking_df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(ranking_df, f"institutions_{counting}", "Institutions", lang, "inst_rank")

    st.divider()
    st.subheader("個別機関の詳細分析 / Institution Profile")
    options = [
        f"{r['institution_name']} ({r['country_code'] or 'N/A'}) — {r['works_count']} works"
        for _, r in ranking_df.iterrows()
    ]
    sel_idx = st.selectbox(
        "研究機関を選択 / Select Institution",
        options=range(len(options)),
        format_func=lambda i: options[i],
    )
    inst_id = str(ranking_df.iloc[sel_idx]["institution_id"])
    prof = analyzer.get_institution_profile(inst_id, flt)
    if not prof or prof["works"].empty:
        return

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("論文数（Full）" if lang == "ja" else "Works (Full)", f"{prof['works_count']:,}")
    with k2:
        render_kpi_card("総被引用数" if lang == "ja" else "Total Citations", f"{prof['total_citations']:,}")
    with k3:
        render_kpi_card("国際共同研究論文数" if lang == "ja" else "Intl. Collab Works", f"{prof['international_works']:,}")
    with k4:
        render_kpi_card("国際共同研究割合" if lang == "ja" else "Intl. Collab Rate", f"{prof['international_rate']:.1f}%")

    st.markdown("<br>", unsafe_allow_html=True)
    if not prof["yearly"].empty:
        fig_y = px.line(
            prof["yearly"],
            x="publication_year",
            y="works_count",
            markers=True,
            color_discrete_sequence=[NAVY_PRIMARY],
            labels={"publication_year": "Year", "works_count": "Works"},
        )
        fig_y.update_layout(height=280, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
        st.plotly_chart(fig_y, use_container_width=True)

    t1, t2, t3, t4 = st.tabs(
        [
            "主要研究者 / Key Researchers",
            "共同研究機関 / Partner Institutions",
            "国別共同研究 / Partner Countries",
            "主要テーマ / Topics",
        ]
    )
    with t1:
        st.dataframe(prof["key_authors"], use_container_width=True, hide_index=True)
    with t2:
        st.dataframe(prof["partner_institutions"], use_container_width=True, hide_index=True)
    with t3:
        if not prof["partner_countries"].empty:
            fig_pc = px.bar(
                prof["partner_countries"].head(15),
                x="country_code",
                y="joint_works",
                color_discrete_sequence=[BLUE_ACCENT],
            )
            fig_pc.update_layout(height=280, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_pc, use_container_width=True)
        st.dataframe(prof["partner_countries"], use_container_width=True, hide_index=True)
    with t4:
        st.dataframe(prof["topics"], use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-11. Country Analysis
# ==============================================================================
def render_country_analysis(analyzer: BibliometricAnalyzer, lang: str) -> None:
    render_page_header(
        "Country Analysis",
        subtitle=(
            "国別の論文数・被引用数・年別推移・国際共同研究・研究分野別構成（Full / Fractional Counting 切替対応）"
            if lang == "ja"
            else "Country-level output, citations, trends, international collaboration, and field profile"
        ),
        badge="Phase 2",
    )

    flt = render_local_filter_bar("country", lang)
    if _check_empty_dataset(analyzer, flt, lang) == 0:
        return

    counting = st.radio(
        "カウント方式 / Counting Method",
        options=["full", "fractional"],
        format_func=lambda x: "Full Counting" if x == "full" else "Fractional Counting",
        horizontal=True,
    )
    st.caption(counting_mode_explanation(counting, lang))

    data = analyzer.get_country_analysis(flt, counting=counting)
    ranking_df = data["ranking"]
    if ranking_df.empty:
        st.warning("国コード情報が付与された論文がありません。" if lang == "ja" else "No country metadata found in filtered works.")
        return

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("国別論文数（上位15か国）" if lang == "ja" else "Top 15 Countries by Works")
        fig_c = px.bar(
            ranking_df.head(15).sort_values("works_count", ascending=True),
            x="works_count",
            y="country_code",
            orientation="h",
            color_discrete_sequence=[NAVY_PRIMARY],
            labels={"works_count": f"Works ({counting})", "country_code": "Country"},
        )
        fig_c.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
        st.plotly_chart(fig_c, use_container_width=True)

    with c2:
        st.subheader("主要国の年別推移（上位6か国）" if lang == "ja" else "Yearly Trend (Top 6 Countries)")
        top6 = ranking_df.head(6)["country_code"].tolist()
        yr_df = data["yearly"][data["yearly"]["country_code"].isin(top6)]
        if not yr_df.empty:
            fig_yr = px.line(
                yr_df,
                x="publication_year",
                y="works_count",
                color="country_code",
                markers=True,
                color_discrete_sequence=PLOTLY_COLORS,
                labels={"publication_year": "Year", "works_count": f"Works ({counting})"},
            )
            fig_yr.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_yr, use_container_width=True)

    st.dataframe(ranking_df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(ranking_df, f"countries_{counting}", "Countries", lang, "ctry_rank")

    t1, t2, t3 = st.tabs(
        [
            "国際共同研究ペア / Collaboration Pairs",
            "研究分野別構成 / Field Composition",
            "国別詳細（主要機関・研究者） / Country Drill-down",
        ]
    )
    with t1:
        collab_df = data["collaborations"]
        if collab_df.empty:
            st.caption("複数国共著の論文がありません。" if lang == "ja" else "No multi-country collaborations found.")
        else:
            st.dataframe(collab_df, use_container_width=True, hide_index=True)
            render_dataframe_export_buttons(collab_df, "country_collaborations", "Collaborations", lang, "ctry_col")
    with t2:
        fields_df = data["fields"]
        if not fields_df.empty:
            top_c = ranking_df.head(10)["country_code"].tolist()
            f_sub = fields_df[fields_df["country_code"].isin(top_c)]
            fig_f = px.bar(
                f_sub,
                x="country_code",
                y="works_count",
                color="field_name",
                color_discrete_sequence=PLOTLY_COLORS,
            )
            fig_f.update_layout(height=360, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_f, use_container_width=True)
            st.dataframe(fields_df, use_container_width=True, hide_index=True)
    with t3:
        sel_country = st.selectbox(
            "国を選択 / Select Country",
            options=ranking_df["country_code"].tolist(),
        )
        detail = analyzer.get_country_detail(sel_country, flt)
        d_left, d_right = st.columns(2)
        with d_left:
            st.markdown(f"**{sel_country}: 主要研究機関 / Top Institutions**")
            st.dataframe(detail["top_institutions"], use_container_width=True, hide_index=True)
        with d_right:
            st.markdown(f"**{sel_country}: 主要研究者 / Top Researchers**")
            st.dataframe(detail["top_authors"], use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-12. Citation Analysis
# ==============================================================================
def render_citation_analysis(analyzer: BibliometricAnalyzer, lang: str) -> None:
    render_page_header(
        "Citation Analysis",
        subtitle=(
            "被引用数分布・出版年別／分野別比較・OpenAlex FWCI と独自データセット相対指標の比較・経年被引用推移"
            if lang == "ja"
            else "Citation rankings, distributions, field/year cohorts, OpenAlex FWCI vs. dataset-relative index, and trajectories"
        ),
        badge="Phase 2",
    )

    flt = render_local_filter_bar("cite", lang)
    data = analyzer.get_citation_analysis(flt)
    works_df = data.get("works", pd.DataFrame())
    render_scope_banner(flt, len(works_df), lang)

    if works_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card("総被引用数" if lang == "ja" else "Total Citations", f"{data['total_citations']:,}")
    with k2:
        render_kpi_card(
            "平均 / 中央値" if lang == "ja" else "Mean / Median",
            f"{data['mean_citations']:.1f} / {data['median_citations']:.1f}",
        )
    with k3:
        render_kpi_card("Dataset h-index", str(data["dataset_h_index"]))
    with k4:
        fwci_str = f"{data['mean_openalex_fwci']:.2f}" if data["mean_openalex_fwci"] is not None else "N/A"
        render_kpi_card("平均 OpenAlex FWCI", fwci_str)
    with k5:
        render_kpi_card(
            "Top 1% / Top 10%",
            f"{data['top_1_pct_count']:,} / {data['top_10_pct_count']:,}",
            subtext="OpenAlex normalized percentile",
        )

    st.markdown("<br>", unsafe_allow_html=True)

    # Clear notice distinguishing OpenAlex FWCI from custom dataset-relative CI
    st.info(
        (
            "指標の区別: `fwci` は **OpenAlex 公式の Field-Weighted Citation Impact**（世界の同分野・同出版年・同種別平均=1.0）です。"
            "`dataset_relative_ci` は **現在の絞り込みデータセット内**における同分野・同出版年・同種別平均に対する独自相対比率であり、OpenAlex 公式指標とは明確に区別して表示しています。"
        )
        if lang == "ja"
        else (
            "Metric Distinction: `fwci` is the official **OpenAlex Field-Weighted Citation Impact** (world cohort average = 1.0). "
            "`dataset_relative_ci` is a **custom dataset-internal ratio** relative to the mean of the same (field, year, type) cohort within the current filter."
        )
    )

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("被引用数分布 / Citation Distribution")
        fig_hist = px.histogram(
            works_df,
            x="cited_by_count",
            nbins=30,
            color_discrete_sequence=[NAVY_PRIMARY],
            labels={"cited_by_count": "Citations"},
        )
        fig_hist.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
        st.plotly_chart(fig_hist, use_container_width=True)

    with c2:
        st.subheader("被引用の経年的変化（年別被引用獲得数）" if lang == "ja" else "Annual Citations Received Over Time")
        traj = data["citation_trajectory"]
        if not traj.empty:
            fig_tr = px.area(
                traj,
                x="citation_year",
                y="citations_received",
                color_discrete_sequence=[BLUE_ACCENT],
                labels={"citation_year": "Calendar Year", "citations_received": "Citations Received"},
            )
            fig_tr.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_tr, use_container_width=True)
        else:
            st.caption("`counts_by_year` データが含まれていません。" if lang == "ja" else "No `counts_by_year` metadata available.")

    t1, t2, t3, t4 = st.tabs(
        [
            "被引用数ランキング / Citation Ranking",
            "出版年別被引用 / By Publication Year",
            "分野別被引用 / By Field",
            "高被引用論文 (Top 10% / 1%) / Highly Cited",
        ]
    )
    ranking_cols = [
        "title", "journal_name", "publication_year", "type",
        "cited_by_count", "fwci", "citation_normalized_percentile",
        "dataset_relative_ci", "field_name", "doi", "updated_at",
    ]
    with t1:
        st.dataframe(works_df[ranking_cols], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(works_df[ranking_cols], "citation_ranking", "Citations", lang, "cite_rank")
    with t2:
        by_y = data["by_year"]
        if not by_y.empty:
            fig_y = px.bar(
                by_y,
                x="publication_year",
                y="mean_citations",
                color_discrete_sequence=[NAVY_PRIMARY],
                labels={"publication_year": "Publication Year", "mean_citations": "Mean Citations"},
            )
            fig_y.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_y, use_container_width=True)
        st.dataframe(by_y, use_container_width=True, hide_index=True)
    with t3:
        st.dataframe(data["by_field"], use_container_width=True, hide_index=True)
    with t4:
        hc = data["high_cited"]
        if hc.empty:
            st.caption("OpenAlex Top 10% / Top 1% に該当する論文はありません。" if lang == "ja" else "No OpenAlex Top 10% / Top 1% works in current filter.")
        else:
            st.dataframe(hc[ranking_cols], use_container_width=True, hide_index=True)

    render_metric_definitions(lang)
