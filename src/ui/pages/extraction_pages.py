"""01. Data Extraction & Search pages: Journal, Keyword & Boolean, and Author Extractors with Full 66-Column Excel/CSV Export."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import pandas as pd
import streamlit as st

from src.config.i18n import t
from src.config.settings import AppSettings
from src.database.repository import ResearchRepository, utc_now_iso
from src.datasource.base import (
    OPENALEX_WORK_TYPES,
    SearchQuery,
    build_boolean_search_query,
)
from src.datasource.openalex_client import OpenAlexClient
from src.datasource.openalex_parser import (
    flatten_openalex_works_full,
    parse_openalex_works,
)
from src.ui.components import (
    render_dataframe_export_buttons,
    render_metric_definitions,
    render_page_header,
)


def _work_type_options() -> list[str]:
    return [""] + OPENALEX_WORK_TYPES


def _format_work_type(val: str, lang: str) -> str:
    if val == "":
        return "すべて / All" if lang == "ja" else "All Types"
    return val


def _run_extraction(
    client: OpenAlexClient,
    repo: ResearchRepository,
    query: SearchQuery,
    display_label: str,
    replace_existing: bool,
    state_prefix: str,
    lang: str,
    register_kw: Optional[str] = None,
) -> None:
    """Execute OpenAlex query, persist to SQLite, and store full 66-column DataFrame for Excel/CSV export."""
    progress_bar = st.progress(0.0)
    status_txt = st.empty()
    started_at = utc_now_iso()

    def on_progress(fetched: int, target: int, page: int) -> None:
        progress_bar.progress(min(1.0, fetched / max(1, target)))
        status_txt.caption(f"Page {page}: {fetched:,} / {target:,} works fetched...")

    with st.spinner("OpenAlex API から全書誌データを取得中..." if lang == "ja" else "Fetching full OpenAlex bibliographic records..."):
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

    full_rows = flatten_openalex_works_full(res.works)
    st.session_state[f"{state_prefix}_df"] = pd.DataFrame(full_rows)
    st.session_state[f"{state_prefix}_meta"] = {
        "label": display_label,
        "total_hits": res.total_hits,
        "fetched_count": len(full_rows),
        "from_cache": res.from_cache,
        "credits_used": res.credits_used,
    }


def _render_extraction_result_panel(state_prefix: str, file_prefix: str, lang: str) -> None:
    df_key = f"{state_prefix}_df"
    if df_key not in st.session_state or st.session_state[df_key].empty:
        return
    df: pd.DataFrame = st.session_state[df_key]
    meta = st.session_state.get(f"{state_prefix}_meta") or {}

    st.success(
        (
            f"抽出完了（`{meta.get('label', '')}`）: OpenAlex 総ヒット **{meta.get('total_hits', len(df)):,} 件** のうち "
            f"**{len(df):,} 件 × {len(df.columns)} 列（全書誌項目・欠損値含む）** を取得・保存しました。"
        )
        if lang == "ja"
        else (
            f"Extracted (`{meta.get('label', '')}`): **{len(df):,}** of **{meta.get('total_hits', len(df)):,}** total hits "
            f"(**{len(df.columns)} bibliographic columns**, preserving missing values)."
        )
    )
    if meta.get("from_cache"):
        st.caption(t("cache_hit_notice", lang=lang))

    render_dataframe_export_buttons(
        df,
        filename_prefix=file_prefix,
        sheet_name="OpenAlex_Full",
        lang=lang,
        key_prefix=f"{state_prefix}_dl",
    )

    st.subheader(
        f"抽出データプレビュー（先頭50件 / 全{len(df):,}件・全{len(df.columns)}列）"
        if lang == "ja"
        else f"Extracted Data Preview (Top 50 of {len(df):,} rows × {len(df.columns)} columns)"
    )
    st.dataframe(df.head(50), use_container_width=True, hide_index=True)


# ==============================================================================
# 01-1. Journal Data Extractor
# ==============================================================================
def render_journal_extractor(
    client: OpenAlexClient,
    repo: ResearchRepository,
    settings: AppSettings,
    lang: str,
) -> None:
    render_page_header(
        "Journal Data Extractor",
        subtitle=(
            "ジャーナル名・ISSN・出版年・論文種別（全25種）を指定して、OpenAlex の全書誌項目を Excel / CSV 抽出します"
            if lang == "ja"
            else "Extract complete OpenAlex bibliographic metadata by journal/ISSN, publication years, and work type"
        ),
    )

    if not settings.has_api_key:
        st.warning(t("api_key_missing", lang=lang))

    with st.form("ext_journal_lookup"):
        c1, c2 = st.columns([4, 1.3])
        with c1:
            j_query = st.text_input(
                "ジャーナル名 または ISSN / Journal Name or ISSN",
                placeholder="例: Internal Medicine / 0918-2918 / Internal Medicine Journal",
            )
        with c2:
            st.markdown("<br>", unsafe_allow_html=True)
            lookup = st.form_submit_button("候補を検索 / Find Journal", use_container_width=True)

    if lookup and j_query.strip():
        try:
            with st.spinner("OpenAlex からジャーナル候補を検索中..."):
                st.session_state["ext_journal_cands"] = client.lookup_sources(
                    j_query.strip(), per_page=15, use_cache=True
                )
        except Exception as exc:
            st.error(f"ジャーナル検索エラー: {exc}")

    cands = st.session_state.get("ext_journal_cands") or []
    if cands:
        labels = [
            f"{c.get('display_name')} | ISSN-L: {c.get('issn_l') or 'N/A'} | "
            f"Publisher: {c.get('host_organization_name') or 'N/A'} | Total Works: {c.get('works_count', 0):,}"
            for c in cands
        ]
        sel_idx = st.selectbox(
            "対象のジャーナルを選択 / Select Exact Journal",
            options=range(len(labels)),
            format_func=lambda i: labels[i],
            key="ext_j_sel",
        )
        chosen = cands[sel_idx]

        current_year = datetime.now(timezone.utc).year
        default_cap = (
            10000
            if (settings.has_api_key and settings.default_max_records <= 200)
            else (min(20000, settings.default_max_records) if settings.has_api_key else 200)
        )

        with st.form("ext_journal_fetch_form"):
            r1, r2, r3, r4 = st.columns([1, 1, 1.4, 1])
            with r1:
                y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2023, step=1)
            with r2:
                y_end = st.number_input("終了年 / End Year", 1900, 2030, current_year, step=1)
            with r3:
                work_type = st.selectbox(
                    "論文種別 / Work Type",
                    options=_work_type_options(),
                    format_func=lambda v: _format_work_type(v, lang),
                )
            with r4:
                max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500)

            k1, k2, k3 = st.columns([3, 1.3, 1.3])
            with k1:
                opt_kw = st.text_input(
                    "誌内キーワード絞り込み（任意・カンマ区切りで複数可）",
                    placeholder="空欄なら全論文を抽出",
                )
            with k2:
                kw_op = st.selectbox(
                    "複数ワード条件",
                    options=["AND", "OR", "RAW"],
                    format_func=lambda x: {"AND": "AND（すべて含む）", "OR": "OR（いずれか）", "RAW": "そのまま検索式"}[x],
                )
            with k3:
                sort_by = st.selectbox(
                    "並び順 / Sort",
                    options=["publication_date:desc", "cited_by_count:desc"],
                    format_func=lambda x: "出版日（新しい順）" if x == "publication_date:desc" else "被引用数（多い順）",
                )

            o1, o2 = st.columns(2)
            with o1:
                replace_prev = st.checkbox("取得成功時に前回の論文データをリセットして入れ替える", value=True)
            with o2:
                exclude_preprints = st.checkbox("preprint を除外（種別「すべて」選択時）", value=False)

            go_btn = st.form_submit_button(
                "このジャーナルの全書誌データを抽出 / Extract Journal Data",
                type="primary",
                use_container_width=True,
            )

        if go_btn:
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
                kw_expr = build_boolean_search_query(opt_kw, operator=kw_op)
                q = SearchQuery(
                    keyword=kw_expr,
                    source_id=str(chosen["id"]),
                    year_start=int(y_start),
                    year_end=int(y_end),
                    work_type=work_type,
                    exclude_preprints=exclude_preprints,
                    sort=sort_by,
                    max_records=int(max_rec),
                    per_page=200 if int(max_rec) > 100 else int(max_rec),
                )
                _run_extraction(
                    client=client,
                    repo=repo,
                    query=q,
                    display_label=f"Journal: {chosen.get('display_name')} ({y_start}–{y_end}, type={work_type or 'all'})",
                    replace_existing=replace_prev,
                    state_prefix="ext_journal",
                    lang=lang,
                )

    _render_extraction_result_panel("ext_journal", "openalex_journal_full", lang)
    render_metric_definitions(lang)


# ==============================================================================
# 01-2. Keyword & Boolean Search
# ==============================================================================
def render_keyword_extractor(
    client: OpenAlexClient,
    repo: ResearchRepository,
    settings: AppSettings,
    lang: str,
) -> None:
    render_page_header(
        "Keyword & Boolean Search",
        subtitle=(
            "単体キーワード・複数キーワード（AND / OR）・年度・論文種別（OpenAlex全25種）を指定して全書誌項目を Excel / CSV 抽出"
            if lang == "ja"
            else "Single or multi-keyword (AND / OR) search with year & full 25 work-type dropdown and complete Excel/CSV export"
        ),
    )

    if not settings.has_api_key:
        st.warning(t("api_key_missing", lang=lang))

    current_year = datetime.now(timezone.utc).year
    default_cap = (
        10000
        if (settings.has_api_key and settings.default_max_records <= 200)
        else (min(20000, settings.default_max_records) if settings.has_api_key else 200)
    )

    with st.form("ext_keyword_form"):
        k1, k2 = st.columns([3, 1.3])
        with k1:
            raw_kw = st.text_area(
                "検索キーワード（単体、または改行・カンマ区切りで複数入力可） / Keywords (single or multiple)",
                placeholder="例（単体）: pancreatic cancer\n例（複数）:\npancreatic cancer\nimmunotherapy",
                height=90,
            )
        with k2:
            kw_op = st.selectbox(
                "複数キーワードの結合条件 / Operator",
                options=["AND", "OR", "RAW"],
                format_func=lambda x: {
                    "AND": "AND（すべての語を含む）",
                    "OR": "OR（いずれかの語を含む）",
                    "RAW": "入力式をそのまま送信 (AND/OR/NOT)",
                }[x],
            )
            sort_by = st.selectbox(
                "並び順 / Sort",
                options=["cited_by_count:desc", "publication_date:desc", "relevance_score:desc"],
                format_func=lambda x: {
                    "cited_by_count:desc": "被引用数（多い順）",
                    "publication_date:desc": "出版日（新しい順）",
                    "relevance_score:desc": "関連度順",
                }[x],
            )

        r1, r2, r3, r4 = st.columns([1, 1, 1.5, 1])
        with r1:
            y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2023, step=1)
        with r2:
            y_end = st.number_input("終了年 / End Year", 1900, 2030, current_year, step=1)
        with r3:
            work_type = st.selectbox(
                "論文種別 / Work Type",
                options=_work_type_options(),
                format_func=lambda v: _format_work_type(v, lang),
            )
        with r4:
            max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500)

        with st.expander("追加絞り込み（ISSN・国・OA・最低被引用数） / Optional Extra Filters", expanded=False):
            e1, e2, e3, e4 = st.columns(4)
            with e1:
                issn = st.text_input("ISSN (例: 0918-2918)", value="")
            with e2:
                country_code = st.text_input("国コード (例: JP, US)", value="")
            with e3:
                oa_opt = st.selectbox("Open Access", options=["All", "OA Only", "Non-OA Only"])
            with e4:
                min_cites = st.number_input("最低被引用数", 0, 100000, 0, step=5)

        o1, o2, o3 = st.columns(3)
        with o1:
            replace_prev = st.checkbox("取得成功時に前回の論文データをリセットして入れ替える", value=True)
        with o2:
            exclude_preprints = st.checkbox("preprint を除外（種別「すべて」選択時）", value=True)
        with o3:
            save_kw = st.checkbox("キーワードを登録保存", value=True)

        submitted = st.form_submit_button(
            "OpenAlex から全書誌データを抽出 / Extract Bibliographic Data",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        kw_expr = build_boolean_search_query(raw_kw, operator=kw_op)
        if not kw_expr and not issn.strip() and not country_code.strip():
            st.error("検索キーワード（または追加フィルタ）を少なくとも1つ入力してください。")
        elif y_start > y_end:
            st.error("開始年は終了年以下にしてください。")
        else:
            if kw_expr:
                st.caption(f"送信した OpenAlex 検索式: `{kw_expr}`")
            is_oa_val = True if oa_opt == "OA Only" else (False if oa_opt == "Non-OA Only" else None)
            q = SearchQuery(
                keyword=kw_expr,
                year_start=int(y_start),
                year_end=int(y_end),
                issn=issn.strip(),
                country_code=country_code.strip().upper(),
                work_type=work_type,
                exclude_preprints=exclude_preprints,
                is_oa=is_oa_val,
                min_citations=int(min_cites) if min_cites > 0 else None,
                sort=sort_by,
                max_records=int(max_rec),
                per_page=200 if int(max_rec) > 100 else int(max_rec),
            )
            _run_extraction(
                client=client,
                repo=repo,
                query=q,
                display_label=f"Keyword: {kw_expr or issn} ({y_start}–{y_end}, type={work_type or 'all'})",
                replace_existing=replace_prev,
                state_prefix="ext_kw",
                lang=lang,
                register_kw=(kw_expr if save_kw and kw_expr else None),
            )

    _render_extraction_result_panel("ext_kw", "openalex_keyword_full", lang)
    render_metric_definitions(lang)


# ==============================================================================
# 01-3. Author Data Extractor
# ==============================================================================
def render_author_extractor(
    client: OpenAlexClient,
    repo: ResearchRepository,
    settings: AppSettings,
    lang: str,
) -> None:
    render_page_header(
        "Author Data Extractor",
        subtitle=(
            "著者名から OpenAlex Author ID を特定（同姓同名分離）し、その著者の全書誌データを Excel / CSV 抽出"
            if lang == "ja"
            else "Disambiguate an author by OpenAlex Author ID and extract complete bibliographic metadata"
        ),
    )

    if not settings.has_api_key:
        st.warning(t("api_key_missing", lang=lang))

    with st.form("ext_author_lookup"):
        a1, a2 = st.columns([4, 1.3])
        with a1:
            a_query = st.text_input("著者名 / Author Name", placeholder="例: Yoshifumi Ubara / Shinya Yamanaka")
        with a2:
            st.markdown("<br>", unsafe_allow_html=True)
            a_btn = st.form_submit_button("著者を検索 / Find Author", use_container_width=True)

    if a_btn and a_query.strip():
        try:
            with st.spinner("OpenAlex から著者候補を検索中..."):
                st.session_state["ext_author_cands"] = client.lookup_authors(
                    a_query.strip(), per_page=15, use_cache=True
                )
        except Exception as exc:
            st.error(f"著者検索エラー: {exc}")

    cands = st.session_state.get("ext_author_cands") or []
    if cands:
        labels = []
        for a in cands:
            insts = a.get("last_known_institutions") or []
            inst_name = insts[0].get("display_name") if insts else "N/A"
            labels.append(
                f"{a.get('display_name')} | {inst_name} | Works: {a.get('works_count', 0):,} | "
                f"ID: {str(a.get('id', '')).split('/')[-1]}"
            )
        idx = st.selectbox(
            "対象の著者を選択 / Select Exact Author",
            options=range(len(labels)),
            format_func=lambda i: labels[i],
            key="ext_a_sel",
        )
        chosen = cands[idx]

        current_year = datetime.now(timezone.utc).year
        default_cap = (
            10000
            if (settings.has_api_key and settings.default_max_records <= 200)
            else (min(20000, settings.default_max_records) if settings.has_api_key else 200)
        )

        with st.form("ext_author_fetch"):
            r1, r2, r3, r4 = st.columns([1, 1, 1.4, 1])
            with r1:
                y_start = st.number_input("開始年", 1900, 2030, 2015, step=1)
            with r2:
                y_end = st.number_input("終了年", 1900, 2030, current_year, step=1)
            with r3:
                work_type = st.selectbox(
                    "論文種別 / Work Type",
                    options=_work_type_options(),
                    format_func=lambda v: _format_work_type(v, lang),
                )
            with r4:
                max_rec = st.number_input("最大取得件数", 10, 20000, default_cap, step=500)

            replace_prev = st.checkbox("取得成功時に前回の論文データをリセットして入れ替える", value=True)
            go_btn = st.form_submit_button(
                "この著者の全書誌データを抽出 / Extract Author Data",
                type="primary",
                use_container_width=True,
            )

        if go_btn:
            if y_start > y_end:
                st.error("開始年は終了年以下にしてください。")
            else:
                q = SearchQuery(
                    author_id=str(chosen["id"]),
                    year_start=int(y_start),
                    year_end=int(y_end),
                    work_type=work_type,
                    sort="publication_date:desc",
                    max_records=int(max_rec),
                    per_page=200 if int(max_rec) > 100 else int(max_rec),
                )
                _run_extraction(
                    client=client,
                    repo=repo,
                    query=q,
                    display_label=f"Author: {chosen.get('display_name')} ({y_start}–{y_end})",
                    replace_existing=replace_prev,
                    state_prefix="ext_author",
                    lang=lang,
                )

    _render_extraction_result_panel("ext_author", "openalex_author_full", lang)
    render_metric_definitions(lang)
