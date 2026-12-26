"""Dashboard page showing real acquired data overview from SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import pandas as pd
import plotly.express as px
import streamlit as st

from src.config.i18n import t
from src.config.settings import AppSettings
from src.config.theme import NAVY_PRIMARY, PLOTLY_COLORS
from src.database.repository import ResearchRepository, utc_now_iso
from src.datasource.base import SearchQuery
from src.datasource.openalex_client import OpenAlexClient
from src.datasource.openalex_parser import (
    flatten_openalex_works_full,
    parse_openalex_works,
)
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_metric_definitions,
    render_page_header,
)


def render_dashboard(
    repo: ResearchRepository,
    settings: AppSettings,
    lang: str,
    client: Optional[OpenAlexClient] = None,
) -> None:
    render_page_header(
        "Dashboard",
        subtitle=(
            "取得済み実データの概要・出版推移・被引用上位論文・研究トピック構成"
            if lang == "ja"
            else "Overview of acquired OpenAlex data, publication trends, top cited works, and topics"
        ),
    )

    # Quick Search & Acquisition Box right on the top page
    if client is not None:
        _render_quick_acquisition_box(client=client, repo=repo, lang=lang)

    summary = repo.get_dashboard_summary()

    # API key status bar
    if settings.has_api_key:
        st.success(f"OpenAlex API: {t('api_key_configured', lang=lang)} ({settings.masked_api_key()})")
    else:
        st.warning(f"OpenAlex API: {t('api_key_missing', lang=lang)}")

    # KPI cards
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            t("kpi_works", lang=lang),
            f"{summary['works_count']:,}",
            subtext=f"{t('kpi_authors', lang=lang)}: {summary['authors_count']:,}",
        )
    with c2:
        render_kpi_card(
            t("kpi_journals", lang=lang),
            f"{summary['registered_journals']:,}",
            subtext=f"{t('kpi_sources', lang=lang)}: {summary['sources_count']:,}",
        )
    with c3:
        render_kpi_card(
            t("kpi_keywords", lang=lang),
            f"{summary['registered_keywords']:,}",
            subtext=f"Topics: {summary['topics_count']:,}",
        )
    with c4:
        latest = summary["latest_fetch"] or "—"
        render_kpi_card(
            t("kpi_last_fetch", lang=lang),
            latest[:10] if latest != "—" else "—",
            subtext=latest[11:19] + " UTC" if len(latest) >= 19 else "No fetches yet",
        )

    st.markdown("<br>", unsafe_allow_html=True)

    # Feature Guide for Sections 01–04 (Title + Subtitle overview)
    _render_feature_guide(lang)

    if summary["works_count"] == 0:
        st.info(t("no_data_yet", lang=lang))
        render_metric_definitions(lang)
        return

    # Charts row
    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.subheader(
            "出版年別 論文数・被引用数" if lang == "ja" else "Works & Citations by Publication Year"
        )
        by_year_df = pd.DataFrame(summary["works_by_year"])
        if not by_year_df.empty:
            fig = px.bar(
                by_year_df,
                x="publication_year",
                y="work_count",
                text="work_count",
                color_discrete_sequence=[NAVY_PRIMARY],
                labels={
                    "publication_year": "出版年" if lang == "ja" else "Publication Year",
                    "work_count": "論文数" if lang == "ja" else "Works",
                },
            )
            fig.update_layout(
                margin=dict(l=10, r=10, t=20, b=10),
                plot_bgcolor="#FFFFFF",
                paper_bgcolor="#FFFFFF",
                height=320,
            )
            st.plotly_chart(fig, use_container_width=True)

    with col_right:
        st.subheader(
            "主要研究トピック（Primary Topic上位）" if lang == "ja" else "Top Primary Research Topics"
        )
        topics_df = pd.DataFrame(summary["top_topics"])
        if not topics_df.empty:
            fig_t = px.bar(
                topics_df.sort_values("work_count", ascending=True),
                x="work_count",
                y="topic_name",
                orientation="h",
                color_discrete_sequence=[PLOTLY_COLORS[1]],
                labels={
                    "work_count": "論文数" if lang == "ja" else "Works",
                    "topic_name": "Topic",
                },
            )
            fig_t.update_layout(
                margin=dict(l=10, r=10, t=20, b=10),
                plot_bgcolor="#FFFFFF",
                paper_bgcolor="#FFFFFF",
                height=320,
            )
            st.plotly_chart(fig_t, use_container_width=True)
        else:
            st.caption("トピック情報が付与された論文がありません。" if lang == "ja" else "No topic metadata available.")

    # Top cited works table
    st.subheader(
        "被引用上位論文（取得済みデータ内）" if lang == "ja" else "Top Cited Works (Acquired Dataset)"
    )
    top_df = pd.DataFrame(summary["top_cited"])
    if not top_df.empty:
        display_df = top_df[
            ["title", "source_name", "publication_year", "cited_by_count", "fwci", "doi", "updated_at"]
        ].rename(
            columns={
                "title": "タイトル" if lang == "ja" else "Title",
                "source_name": "ジャーナル" if lang == "ja" else "Journal",
                "publication_year": "出版年" if lang == "ja" else "Year",
                "cited_by_count": "被引用数" if lang == "ja" else "Citations",
                "fwci": "FWCI",
                "doi": "DOI",
                "updated_at": "取得日時 (UTC)" if lang == "ja" else "Fetched At (UTC)",
            }
        )
        st.dataframe(display_df, use_container_width=True, hide_index=True)

    # Recent acquisition logs
    st.subheader(
        "最近のデータ取得ログ" if lang == "ja" else "Recent Data Acquisition Logs"
    )
    logs_df = pd.DataFrame(summary["recent_logs"])
    if not logs_df.empty:
        st.dataframe(logs_df, use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


def _render_feature_guide(lang: str) -> None:
    """Display a 2x2 overview of 01–04 categories with titles and subtitles."""
    guide_title = (
        "分析メニュー一覧（02〜05 タイトル＆サブタイトルガイド）"
        if lang == "ja"
        else "Analytics Menu Guide (02–05 Titles & Subtitles)"
    )
    with st.expander(guide_title, expanded=True):
        sections = [
            (
                "02. Journal Intelligence",
                "ジャーナルの出版実績・競合比較・研究領域・引用フローを分析"
                if lang == "ja"
                else "Journal performance, benchmarking, topic positioning & citation flow",
                [
                    ("Journal Analysis", "単一ジャーナルの出版数・被引用・OA・国際共著の経年分析" if lang == "ja" else "Single-journal output, citations, OA & intl. collaboration"),
                    ("Journal Benchmarking", "複数ジャーナルを同分野・同年代で多角的に比較" if lang == "ja" else "Multi-journal cohort-aware competitive comparison"),
                    ("Journal Topic Positioning", "ジャーナル別の研究テーマ構成・共通／固有領域を可視化" if lang == "ja" else "Topic share heatmap, shared vs. unique themes"),
                    ("Citation Flow", "どのジャーナルがどのジャーナルを引用しているかを可視化" if lang == "ja" else "Directed journal-to-journal citation flow"),
                ],
            ),
            (
                "03. Research Intelligence",
                "注目論文・研究トレンド・新興研究領域・階層別トピックを把握"
                if lang == "ja"
                else "Hot papers, trend detection, emerging topics & taxonomy analysis",
                [
                    ("Hot Paper Finder", "総被引用・被引用速度・パーセンタイルから注目論文を抽出" if lang == "ja" else "All-time, Recent, and Emerging hot papers"),
                    ("Research Trend Detector", "TF-IDF / NMF / LDA / Burst / Topic変遷で研究動向を分析" if lang == "ja" else "Keyword, TF-IDF, NMF, LDA, burst & topic evolution"),
                    ("Emerging Research Topics", "成長率・研究者／機関拡大・継続性から新興テーマを抽出" if lang == "ja" else "Fast-growing, sustained emerging topics"),
                    ("Topic Analysis", "Domain→Field→Subfield→Topic 階層別の規模とFWCI分析" if lang == "ja" else "Hierarchical OpenAlex taxonomy volume & FWCI"),
                ],
            ),
            (
                "04. Bibliometric Analysis",
                "著者・研究機関・国・被引用・共著＆引用ネットワークを詳細分析"
                if lang == "ja"
                else "Author, institution, country, citation metrics & networks",
                [
                    ("Author Analysis", "Author ID基準で同姓同名を分離した著者別の実績・共著分析" if lang == "ja" else "Disambiguated author output, h-index & co-authors"),
                    ("Institution Analysis", "研究機関別の論文数・国際共同研究割合・共同研究機関を分析" if lang == "ja" else "Institution output, partners & intl. collaboration"),
                    ("Country Analysis", "国別の論文数・被引用・国際共同研究（Full/Fractional切替）" if lang == "ja" else "Country output & collaborations (Full/Fractional)"),
                    ("Citation Analysis", "被引用分布・FWCI・独自コホート指標・経年被引用推移" if lang == "ja" else "Citation distribution, OpenAlex FWCI & trajectories"),
                    ("Co-authorship Network", "著者間の共著ネットワーク・コミュニティ検出・中心性分析" if lang == "ja" else "Interactive co-authorship graph & communities"),
                    ("Citation Network", "論文間の引用ネットワーク可視化と中心的論文（PageRank）抽出" if lang == "ja" else "Directed citation graph & central papers"),
                ],
            ),
            (
                "05. Editorial Intelligence",
                "編集企画・特集立案・著者探索・アラート・戦略レポート出力を支援"
                if lang == "ja"
                else "Research gaps, special issues, outreach, alerts & reports",
                [
                    ("Research Gap Finder", "全体・競合誌と自誌を比較し、未カバーの成長領域を発見" if lang == "ja" else "Compare target vs. competitors to find uncovered gaps"),
                    ("Special Issue Planner", "新興テーマから特集企画候補と根拠データ・編集候補を提示" if lang == "ja" else "Evidence-backed special issue themes & guest editors"),
                    ("Author & Institution Discovery", "特定テーマの有力研究者・機関を招待総説候補として探索" if lang == "ja" else "Find active researchers & institutions for outreach"),
                    ("Research Alert", "ウォッチ対象の一括更新と新着論文・被引用急増の検知" if lang == "ja" else "Watchlist refresh, new works & citation movers"),
                    ("Journal Strategy Report", "ジャーナル総合分析レポート（9項目）をPDF・Excel出力" if lang == "ja" else "Export 9-section strategy report to PDF & Excel"),
                ],
            ),
        ]

        row1 = st.columns(2)
        row2 = st.columns(2)
        slots = [row1[0], row1[1], row2[0], row2[1]]
        for col, (sec_title, sec_sub, items) in zip(slots, sections):
            with col:
                st.markdown(f"#### {sec_title}")
                st.caption(sec_sub)
                lines = "\n".join(f"- **{name}** — {desc}" for name, desc in items)
                st.markdown(lines)


def _execute_and_store_quick_query(
    client: OpenAlexClient,
    repo: ResearchRepository,
    query: SearchQuery,
    display_label: str,
    lang: str,
    register_kw: Optional[str] = None,
    replace_existing: bool = True,
) -> None:
    """Run OpenAlex query, persist to SQLite, and cache extracted DataFrame for instant download."""
    started_at = utc_now_iso()
    progress_bar = st.progress(0.0)
    status_txt = st.empty()

    def on_progress(fetched: int, target: int, page: int) -> None:
        progress_bar.progress(min(1.0, fetched / max(1, target)))
        status_txt.caption(f"Page {page}: {fetched:,} / {target:,} works fetched...")

    with st.spinner("OpenAlex API から取得中..." if lang == "ja" else "Fetching from OpenAlex API..."):
        res = client.search_works(query=query, use_cache=True, progress_callback=on_progress)

    progress_bar.empty()
    status_txt.empty()

    repo.log_acquisition(
        endpoint="works",
        query_params=query.to_dict(),
        status=res.status,
        http_status=res.http_status,
        fetched_count=res.fetched_count,
        started_at=started_at,
        credits_used=res.credits_used,
        error_message=res.error_message,
    )
    repo.log_search_history(
        query_label=query.label(),
        query_params=query.to_dict(),
        total_hits=res.total_hits,
        fetched_count=res.fetched_count,
        status=res.status,
        error_message=res.error_message,
    )

    if res.status == "error":
        st.error(f"{t('search_api_error', lang=lang)}\n\n{res.error_message}")
        return
    if res.status == "empty":
        st.warning(t("search_zero_results", lang=lang))
        return

    parsed = parse_openalex_works(res.works)
    if replace_existing:
        repo.clear_works_data()
    repo.upsert_parsed_works(parsed)
    if register_kw:
        repo.register_keyword(register_kw, filter_params=query.to_dict())

    extracted_rows = flatten_openalex_works_full(res.works)
    st.session_state["last_extracted_df"] = pd.DataFrame(extracted_rows)
    st.session_state["last_extracted_meta"] = {
        "label": display_label,
        "total_hits": res.total_hits,
        "fetched_count": len(extracted_rows),
        "from_cache": res.from_cache,
    }
    st.rerun()


def _render_quick_acquisition_box(
    client: OpenAlexClient,
    repo: ResearchRepository,
    lang: str,
) -> None:
    """Quick search & acquisition box with selectable Search Mode (Keyword / Journal / Author)."""
    current_year = datetime.now(timezone.utc).year
    with st.container(border=True):
        st.markdown(
            "#### クイックデータ取得（OpenAlex 検索）"
            if lang == "ja"
            else "#### Quick Data Acquisition (OpenAlex Search)"
        )

        search_mode = st.radio(
            "検索タイプ / Search Mode",
            options=["journal", "keyword", "author"],
            format_func=lambda m: (
                {
                    "journal": "ジャーナル名・ISSN検索（雑誌指定）",
                    "keyword": "キーワード検索（論文タイトル・抄録）",
                    "author": "著者名検索（著者指定）",
                }[m]
                if lang == "ja"
                else {
                    "journal": "Journal Name / ISSN Search",
                    "keyword": "Keyword Search (Title & Abstract)",
                    "author": "Author Name Search",
                }[m]
            ),
            horizontal=True,
            key="dash_search_mode",
        )

        has_key = client.settings.has_api_key
        cfg_max = client.settings.default_max_records
        default_cap = (10000 if cfg_max <= 200 else min(20000, cfg_max)) if has_key else 200
        if not has_key:
            st.info(
                "※ 201件以上（例: 2,000〜10,000件）を一括取得するには OpenAlex の無料APIキーが必要です。"
                "左メニュー「05. Data Management > API Settings」でキーを設定すると、最大 20,000 件まで自動ページネーションで取得できます（未設定時は 200 件まで取得可能）。"
                if lang == "ja"
                else "Fetching >200 records (up to 20,000) requires a free OpenAlex API key in '05. Data Management > API Settings'."
            )

        replace_mode = st.checkbox(
            "取得成功時に前回の論文データをリセットして入れ替える（デフォルトON・APIエラー時は削除しません）"
            if lang == "ja"
            else "Reset previous works on successful fetch (default ON; never deletes on API error)",
            value=True,
            key="dash_replace_mode",
        )

        # ---- Mode 1: Journal Name / ISSN Search ----
        if search_mode == "journal":
            st.caption(
                "特定の学術誌（例: Internal Medicine, New England Journal of Medicine, 0918-2918）の全論文を正確に抽出します。"
                if lang == "ja"
                else "Find the exact journal by name or ISSN, then fetch its published works."
            )
            with st.form("dash_journal_lookup_form"):
                j1, j2 = st.columns([4, 1.3])
                with j1:
                    j_query = st.text_input(
                        "ジャーナル名 または ISSN",
                        placeholder="例: Internal Medicine / 0918-2918 / Nature",
                    )
                with j2:
                    st.markdown("<br>", unsafe_allow_html=True)
                    lookup_btn = st.form_submit_button(
                        "候補を検索 / Find Journal",
                        use_container_width=True,
                    )
            if lookup_btn and j_query.strip():
                try:
                    with st.spinner("OpenAlex からジャーナル候補を検索中..."):
                        st.session_state["dash_journal_candidates"] = client.lookup_sources(
                            j_query.strip(), per_page=15, use_cache=True
                        )
                except Exception as exc:
                    st.error(f"ジャーナル検索エラー: {exc}")

            candidates = st.session_state.get("dash_journal_candidates") or []
            if candidates:
                cand_labels = [
                    f"{c.get('display_name')}  |  ISSN-L: {c.get('issn_l') or 'N/A'}  |  "
                    f"Publisher: {c.get('host_organization_name') or 'N/A'}  |  "
                    f"Total Works: {c.get('works_count', 0):,}"
                    for c in candidates
                ]
                sel_idx = st.selectbox(
                    "対象のジャーナルを選択 / Select Exact Journal",
                    options=range(len(cand_labels)),
                    format_func=lambda i: cand_labels[i],
                    key="dash_journal_sel_idx",
                )
                chosen = candidates[sel_idx]

                with st.form("dash_journal_fetch_form"):
                    c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1.4, 1.5])
                    with c1:
                        y_start = st.number_input("開始年", 1900, 2030, 2023, step=1, key="dj_ys")
                    with c2:
                        y_end = st.number_input("終了年", 1900, 2030, current_year, step=1, key="dj_ye")
                    with c3:
                        max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500, key="dj_max")
                    with c4:
                        sort_by = st.selectbox(
                            "並び順",
                            options=["publication_date:desc", "cited_by_count:desc"],
                            format_func=lambda x: "出版日（新しい順）" if x == "publication_date:desc" else "被引用数（多い順）",
                            key="dj_sort",
                        )
                    with c5:
                        st.markdown("<br>", unsafe_allow_html=True)
                        fetch_j_btn = st.form_submit_button(
                            "このジャーナルの論文を取得",
                            type="primary",
                            use_container_width=True,
                        )
                if fetch_j_btn:
                    if y_start > y_end:
                        st.error("開始年は終了年以下にしてください。")
                    else:
                        repo.register_journal(
                            source_id=str(chosen["id"]),
                            display_name=str(chosen.get("display_name") or ""),
                            issn_l=chosen.get("issn_l"),
                            role="watch",
                            preserve_role=True,
                        )
                        q = SearchQuery(
                            source_id=str(chosen["id"]),
                            year_start=int(y_start),
                            year_end=int(y_end),
                            sort=sort_by,
                            max_records=int(max_rec),
                            per_page=200 if int(max_rec) > 100 else int(max_rec),
                        )
                        _execute_and_store_quick_query(
                            client=client,
                            repo=repo,
                            query=q,
                            display_label=f"Journal: {chosen.get('display_name')} ({y_start}–{y_end})",
                            lang=lang,
                            replace_existing=replace_mode,
                        )

        # ---- Mode 2: Keyword Search ----
        elif search_mode == "keyword":
            st.caption(
                "論文タイトル・抄録・本文にキーワードを含む論文を分野横断で抽出します。"
                if lang == "ja"
                else "Search across all journals by title, abstract, and full-text keywords."
            )
            with st.form("dashboard_quick_fetch_form"):
                c1, c2, c3, c4, c5 = st.columns([3, 1, 1, 1, 1.4])
                with c1:
                    keyword = st.text_input(
                        "抽出キーワード / Keyword",
                        placeholder="例: pancreatic cancer, immunotherapy, CRISPR",
                    )
                with c2:
                    y_start = st.number_input("開始年", 1900, 2030, current_year - 3, step=1, key="dk_ys")
                with c3:
                    y_end = st.number_input("終了年", 1900, 2030, current_year, step=1, key="dk_ye")
                with c4:
                    max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500, key="dk_max")
                with c5:
                    st.markdown("<br>", unsafe_allow_html=True)
                    submitted = st.form_submit_button(
                        "取得して保存 / Fetch",
                        type="primary",
                        use_container_width=True,
                    )

            if submitted:
                if not keyword.strip():
                    st.error("キーワードを入力してください。" if lang == "ja" else "Please enter a keyword.")
                elif y_start > y_end:
                    st.error("開始年は終了年以下にしてください。" if lang == "ja" else "Start year must be <= End year.")
                else:
                    q = SearchQuery(
                        keyword=keyword.strip(),
                        year_start=int(y_start),
                        year_end=int(y_end),
                        sort="cited_by_count:desc",
                        max_records=int(max_rec),
                        per_page=200 if int(max_rec) > 100 else int(max_rec),
                    )
                    _execute_and_store_quick_query(
                        client=client,
                        repo=repo,
                        query=q,
                        display_label=f"Keyword: {keyword.strip()} ({y_start}–{y_end})",
                        lang=lang,
                        register_kw=keyword.strip(),
                        replace_existing=replace_mode,
                    )

        # ---- Mode 3: Author Name Search ----
        elif search_mode == "author":
            st.caption(
                "著者名から OpenAlex Author ID を特定し（同姓同名を区別）、その著者の論文を取得します。"
                if lang == "ja"
                else "Disambiguate an author by OpenAlex Author ID and fetch their works."
            )
            with st.form("dash_author_lookup_form"):
                a1, a2 = st.columns([4, 1.3])
                with a1:
                    a_query = st.text_input("著者名 / Author Name", placeholder="例: Shinya Yamanaka")
                with a2:
                    st.markdown("<br>", unsafe_allow_html=True)
                    a_lookup_btn = st.form_submit_button("著者を検索 / Find Author", use_container_width=True)
            if a_lookup_btn and a_query.strip():
                try:
                    with st.spinner("OpenAlex から著者候補を検索中..."):
                        st.session_state["dash_author_candidates"] = client.lookup_authors(
                            a_query.strip(), per_page=15, use_cache=True
                        )
                except Exception as exc:
                    st.error(f"著者検索エラー: {exc}")

            a_cands = st.session_state.get("dash_author_candidates") or []
            if a_cands:
                a_labels = []
                for a in a_cands:
                    insts = a.get("last_known_institutions") or []
                    inst_name = insts[0].get("display_name") if insts else "N/A"
                    a_labels.append(
                        f"{a.get('display_name')}  |  {inst_name}  |  "
                        f"Works: {a.get('works_count', 0):,}  |  ID: {str(a.get('id', '')).split('/')[-1]}"
                    )
                a_idx = st.selectbox(
                    "対象の著者を選択 / Select Exact Author",
                    options=range(len(a_labels)),
                    format_func=lambda i: a_labels[i],
                    key="dash_author_sel_idx",
                )
                chosen_a = a_cands[a_idx]
                with st.form("dash_author_fetch_form"):
                    c1, c2, c3, c4 = st.columns([1, 1, 1, 1.5])
                    with c1:
                        y_start = st.number_input("開始年", 1900, 2030, 2015, step=1, key="da_ys")
                    with c2:
                        y_end = st.number_input("終了年", 1900, 2030, current_year, step=1, key="da_ye")
                    with c3:
                        max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500, key="da_max")
                    with c4:
                        st.markdown("<br>", unsafe_allow_html=True)
                        fetch_a_btn = st.form_submit_button(
                            "この著者の論文を取得",
                            type="primary",
                            use_container_width=True,
                        )
                if fetch_a_btn:
                    q = SearchQuery(
                        author_id=str(chosen_a["id"]),
                        year_start=int(y_start),
                        year_end=int(y_end),
                        sort="publication_date:desc",
                        max_records=int(max_rec),
                        per_page=200 if int(max_rec) > 100 else int(max_rec),
                    )
                    _execute_and_store_quick_query(
                        client=client,
                        repo=repo,
                        query=q,
                        display_label=f"Author: {chosen_a.get('display_name')} ({y_start}–{y_end})",
                        lang=lang,
                        replace_existing=replace_mode,
                    )

        # Keep latest extracted results & CSV/Excel download buttons visible right under the search box
        if "last_extracted_df" in st.session_state and not st.session_state["last_extracted_df"].empty:
            meta = st.session_state.get("last_extracted_meta") or {}
            ext_df = st.session_state["last_extracted_df"]
            st.success(
                (
                    f"直近の抽出結果（`{meta.get('label', meta.get('keyword', ''))}`）: "
                    f"OpenAlex 総ヒット **{meta.get('total_hits', len(ext_df)):,} 件** のうち **{len(ext_df):,} 件** を取得・保存しました。"
                )
                if lang == "ja"
                else (
                    f"Latest Extraction (`{meta.get('label', meta.get('keyword', ''))}`): "
                    f"Fetched & saved **{len(ext_df):,}** of **{meta.get('total_hits', len(ext_df)):,}** total hits."
                )
            )
            render_dataframe_export_buttons(
                ext_df,
                filename_prefix="openalex_extracted",
                sheet_name="ExtractedWorks",
                lang=lang,
                key_prefix="dash_quick_dl",
            )
            with st.expander(
                f"抽出結果プレビュー（先頭50件 / 全{len(ext_df):,}件）"
                if lang == "ja"
                else f"Preview Extracted Works (Top 50 of {len(ext_df):,})",
                expanded=False,
            ):
                st.dataframe(ext_df.head(50), use_container_width=True, hide_index=True)
