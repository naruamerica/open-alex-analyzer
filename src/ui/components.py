"""Reusable UI components (KPI cards, headers, planned-phase notices, metric definitions)."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Optional

import pandas as pd
import streamlit as st

from src.analytics.common_filters import LocalFilter
from src.config.i18n import t
from src.datasource.base import OPENALEX_WORK_TYPES
from src.export.tabular import records_to_csv_bytes, records_to_excel_bytes


def render_page_header(title: str, subtitle: str = "", badge: Optional[str] = None) -> None:
    badge_html = (
        f' <span class="rip-badge-phase">{html.escape(badge)}</span>'
        if badge and not badge.lower().startswith("phase")
        else ""
    )
    sub_html = (
        f'<div class="rip-subtitle">{html.escape(subtitle)}</div>' if subtitle else ""
    )
    st.markdown(
        f"""
        <div class="rip-header">
            <h1 style="margin-bottom: 0.25rem;">{html.escape(title)}{badge_html}</h1>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: str, subtext: str = "") -> None:
    sub_html = (
        f'<div class="rip-kpi-sub">{html.escape(subtext)}</div>' if subtext else ""
    )
    st.markdown(
        f"""
        <div class="rip-kpi-card">
            <div class="rip-kpi-label">{html.escape(label)}</div>
            <div class="rip-kpi-value">{html.escape(value)}</div>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_planned_feature(page_name: str, phase_label: str, lang: str, summary: str = "") -> None:
    """Explicitly mark unimplemented roadmap pages without displaying dummy data."""
    render_page_header(page_name, badge=phase_label)
    st.info(t("coming_soon_body", lang=lang, phase=phase_label))
    if summary:
        st.markdown(summary)


def render_metric_definitions(lang: str) -> None:
    """Display transparent calculation definitions and data provenance."""
    with st.expander(t("metrics_definition_title", lang=lang), expanded=False):
        if lang == "ja":
            st.markdown(
                """
                - **データソース**: OpenAlex REST API（取得済みデータをローカル SQLite に保存して集計）
                - **被引用数 (`cited_by_count`)**: 各レコードの最新取得時点における OpenAlex 実測値。日次で `citation_snapshots` にも記録します。
                - **FWCI (`fwci`)**: OpenAlex が算出する Field-Weighted Citation Impact（同分野・同出版年・同論文種別の世界平均を `1.0` とした比率）。未算出の論文種別では `NULL` となり、推定値で補完しません。
                - **正規化被引用パーセンタイル (`citation_normalized_percentile`)**: OpenAlex が算出する同分野・同年代内での相対パーセンタイル（0.0〜1.0）。
                - **著者名寄せ**: 同姓同名による誤統合を防ぐため、OpenAlex Author ID を一意識別子として使用します。
                """
            )
        else:
            st.markdown(
                """
                - **Data Source**: OpenAlex REST API (persisted locally in SQLite for reproducible analysis).
                - **Citations (`cited_by_count`)**: Measured OpenAlex count as of each record's `updated_at` timestamp; daily snapshots are saved in `citation_snapshots`.
                - **FWCI (`fwci`)**: OpenAlex-native Field-Weighted Citation Impact (`1.0` = world average for same subfield, publication year, and document type). Left `NULL` when unavailable; never fabricated.
                - **Normalized Citation Percentile**: OpenAlex-native `citation_normalized_percentile` (0.0–1.0).
                - **Author Disambiguation**: Uses OpenAlex Author ID as the primary identifier to avoid conflating homonymous authors.
                """
            )


def render_local_filter_bar(key_prefix: str, lang: str) -> LocalFilter:
    """Unified filter bar shared across all analysis pages (Section 5)."""
    current_year = datetime.now(timezone.utc).year
    with st.expander(
        "検索・絞り込み条件 / Search & Filter Criteria" if lang == "ja" else "Search & Filter Criteria",
        expanded=False,
    ):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        with c1:
            keyword = st.text_input(
                "キーワード（タイトル・抄録） / Keyword",
                value="",
                key=f"{key_prefix}_kw",
            )
        with c2:
            year_start = st.number_input(
                "出版年（開始） / Start Year",
                min_value=1900,
                max_value=2030,
                value=1990,
                step=1,
                key=f"{key_prefix}_ys",
            )
        with c3:
            year_end = st.number_input(
                "出版年（終了） / End Year",
                min_value=1900,
                max_value=2030,
                value=current_year,
                step=1,
                key=f"{key_prefix}_ye",
            )
        with c4:
            work_type = st.selectbox(
                "論文種別 / Work Type",
                options=[""] + OPENALEX_WORK_TYPES,
                format_func=lambda v: ("すべて / All" if lang == "ja" else "All Types") if v == "" else v,
                index=0,
                key=f"{key_prefix}_wt",
            )

        c5, c6, c7, c8 = st.columns([1, 1, 1, 1])
        with c5:
            country_code = st.text_input(
                "国コード (例: JP, US)",
                value="",
                key=f"{key_prefix}_cc",
            )
        with c6:
            topic_name = st.text_input(
                "Topic キーワード",
                value="",
                key=f"{key_prefix}_tp",
            )
        with c7:
            min_citations = st.number_input(
                "最低被引用数 / Min Citations",
                min_value=0,
                max_value=100000,
                value=0,
                step=5,
                key=f"{key_prefix}_mc",
            )
        with c8:
            oa_only = st.checkbox(
                "Open Access のみ / OA Only",
                value=False,
                key=f"{key_prefix}_oa",
            )

        # Journal filter (Registered journals only / Specific journals)
        from src.analytics.journal import JournalAnalyzer

        j_df = JournalAnalyzer().list_available_journals()
        c9, c10 = st.columns([1, 3])
        with c9:
            registered_only = st.checkbox(
                "登録済みジャーナルのみ / Registered Journals Only",
                value=False,
                key=f"{key_prefix}_reg_only",
            )
        with c10:
            if not j_df.empty:
                j_map = {
                    f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
                    for _, r in j_df.iterrows()
                }
                sel_j_labels = st.multiselect(
                    "ジャーナルで絞り込み / Filter by Journal",
                    options=list(j_map.keys()),
                    default=[],
                    key=f"{key_prefix}_journals",
                )
                selected_source_ids = tuple(j_map[lbl] for lbl in sel_j_labels)
            else:
                selected_source_ids = ()

    return LocalFilter(
        keyword=keyword.strip(),
        year_start=int(year_start) if year_start > 1900 else None,
        year_end=int(year_end) if year_end < current_year else int(year_end),
        work_type=work_type,
        oa_only=oa_only,
        min_citations=int(min_citations),
        country_code=country_code.strip().upper(),
        source_ids=selected_source_ids,
        registered_only=registered_only,
        topic_name=topic_name.strip(),
    )


def render_scope_banner(flt: LocalFilter, total_works: int, lang: str) -> None:
    """Display active filter scope and sample size transparently (Section 7)."""
    label = (
        f"<strong>集計対象:</strong> {total_works:,} 件の保存済み論文 &nbsp;|&nbsp; "
        f"<strong>適用条件:</strong> {html.escape(flt.describe(lang))}"
        if lang == "ja"
        else f"<strong>Analysis Scope:</strong> {total_works:,} stored works &nbsp;|&nbsp; "
        f"<strong>Filters:</strong> {html.escape(flt.describe(lang))}"
    )
    st.markdown(f'<div class="rip-meta-bar">{label}</div>', unsafe_allow_html=True)


def render_dataframe_export_buttons(
    df: pd.DataFrame,
    filename_prefix: str,
    sheet_name: str,
    lang: str,
    key_prefix: str,
) -> None:
    """Render compact CSV and Excel download buttons for any analysis DataFrame."""
    if df.empty:
        return
    records = df.to_dict(orient="records")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    b1, b2, _ = st.columns([1, 1, 4])
    with b1:
        st.download_button(
            "CSV 出力" if lang == "ja" else "Export CSV",
            data=records_to_csv_bytes(records),
            file_name=f"{filename_prefix}_{ts}.csv",
            mime="text/csv",
            key=f"{key_prefix}_csv",
            use_container_width=True,
        )
    with b2:
        st.download_button(
            "Excel 出力" if lang == "ja" else "Export Excel",
            data=records_to_excel_bytes({sheet_name: records}),
            file_name=f"{filename_prefix}_{ts}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{key_prefix}_xlsx",
            use_container_width=True,
        )
