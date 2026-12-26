"""05. Data Management pages: Acquisition, Search History, Cache, Export Center, API Settings."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from src.config.i18n import t
from src.config.settings import AppSettings, env_key_source, save_settings
from src.database.cache import SQLiteCache
from src.database.repository import ResearchRepository, utc_now_iso
from src.datasource.base import OPENALEX_WORK_TYPES, SearchQuery
from src.datasource.openalex_client import OpenAlexClient
from src.datasource.openalex_parser import (
    flatten_openalex_works_full,
    parse_openalex_works,
)
from src.export.tabular import records_to_csv_bytes, records_to_excel_bytes
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_metric_definitions,
    render_page_header,
)


def render_data_acquisition(
    client: OpenAlexClient,
    repo: ResearchRepository,
    settings: AppSettings,
    lang: str,
) -> None:
    render_page_header(
        "Data Acquisition",
        subtitle=(
            "OpenAlex REST API から実データを取得し、SQLite データベースへ保存します"
            if lang == "ja"
            else "Acquire real scholarly works from the OpenAlex REST API and store them in SQLite"
        ),
        badge="Phase 1",
    )

    if not settings.has_api_key:
        st.warning(t("api_key_missing", lang=lang))

    with st.form("data_acquisition_form"):
        col1, col2, col3 = st.columns([2, 1, 1])
        with col1:
            keyword = st.text_input(
                "キーワード / Keyword",
                placeholder="e.g. pancreatic cancer, immunotherapy, CRISPR",
            )
        with col2:
            year_start = st.number_input(
                "出版年（開始） / Start Year",
                min_value=1900,
                max_value=2030,
                value=2022,
                step=1,
            )
        with col3:
            year_end = st.number_input(
                "出版年（終了） / End Year",
                min_value=1900,
                max_value=2030,
                value=datetime.now(timezone.utc).year,
                step=1,
            )

        with st.expander("詳細フィルタ / Advanced Filters", expanded=False):
            f1, f2, f3 = st.columns(3)
            with f1:
                issn = st.text_input("ISSN (例: 0028-4793)", value="")
                source_id = st.text_input("OpenAlex Source ID (例: S137773608)", value="")
                author_id = st.text_input("OpenAlex Author ID (例: A5023888391)", value="")
            with f2:
                institution_id = st.text_input("OpenAlex Institution ID (例: I136199984)", value="")
                country_code = st.text_input("国コード ISO-2 (例: JP, US, GB)", value="")
                topic_id = st.text_input("OpenAlex Topic ID (例: T11636)", value="")
            with f3:
                work_type = st.selectbox(
                    "論文種別 / Work Type",
                    options=[""] + OPENALEX_WORK_TYPES,
                    format_func=lambda v: ("すべて / All" if lang == "ja" else "All Types") if v == "" else v,
                    index=0,
                )
                oa_filter = st.selectbox(
                    "Open Access",
                    options=["All", "OA Only", "Non-OA Only"],
                    index=0,
                )
                min_citations = st.number_input(
                    "最低被引用数 / Min Citations",
                    min_value=0,
                    max_value=100000,
                    value=0,
                    step=5,
                )

        c_opt1, c_opt2, c_opt3, c_opt4 = st.columns([2, 1, 1, 1])
        with c_opt1:
            sort_by = st.selectbox(
                "並び順 / Sort",
                options=[
                    "cited_by_count:desc",
                    "publication_date:desc",
                    "relevance_score:desc",
                ],
                index=0,
            )
        with c_opt2:
            max_records = st.number_input(
                "最大取得件数 / Max Records",
                min_value=10,
                max_value=20000,
                value=10000 if settings.has_api_key else 200,
                step=500,
            )
        with c_opt3:
            use_cache = st.checkbox("キャッシュ利用 / Use Cache", value=True)
        with c_opt4:
            save_kw = st.checkbox("キーワード登録 / Save Keyword", value=True)
        replace_prev = st.checkbox(
            "取得成功時に前回の論文データをリセットして入れ替える（APIエラー時は既存データを保護）"
            if lang == "ja"
            else "Reset previous works on successful fetch (existing data preserved on API error)",
            value=True,
        )

        submitted = st.form_submit_button(
            "OpenAlex から取得して保存 / Fetch & Save",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        if year_start > year_end:
            st.error("出版年の開始は終了以下にしてください。" if lang == "ja" else "Start year must be <= End year.")
            return

        if not any([keyword.strip(), issn.strip(), source_id.strip(), author_id.strip(), institution_id.strip(), country_code.strip(), topic_id.strip()]):
            st.error(
                "キーワードまたは詳細フィルタを少なくとも1つ指定してください。"
                if lang == "ja"
                else "Please specify at least one keyword or filter criterion."
            )
            return

        is_oa_val = True if oa_filter == "OA Only" else (False if oa_filter == "Non-OA Only" else None)
        query = SearchQuery(
            keyword=keyword.strip(),
            year_start=int(year_start),
            year_end=int(year_end),
            author_id=author_id.strip(),
            institution_id=institution_id.strip(),
            country_code=country_code.strip().upper(),
            source_id=source_id.strip(),
            issn=issn.strip(),
            topic_id=topic_id.strip(),
            work_type=work_type,
            is_oa=is_oa_val,
            min_citations=int(min_citations) if min_citations > 0 else None,
            sort=sort_by,
            max_records=int(max_records),
            per_page=200 if int(max_records) > 100 else int(max_records),
        )

        progress_bar = st.progress(0.0)
        status_text = st.empty()
        started_at = utc_now_iso()

        def on_progress(fetched: int, target: int, page: int) -> None:
            ratio = min(1.0, fetched / max(1, target))
            progress_bar.progress(ratio)
            status_text.caption(
                f"Page {page}: {fetched:,} / {target:,} works fetched..."
            )

        with st.spinner("OpenAlex API へ問い合わせ中..." if lang == "ja" else "Querying OpenAlex API..."):
            result = client.search_works(
                query=query,
                use_cache=use_cache,
                progress_callback=on_progress,
            )

        progress_bar.empty()
        status_text.empty()

        # Log acquisition & search history regardless of outcome
        repo.log_acquisition(
            endpoint="works",
            query_params=query.to_dict(),
            status=result.status,
            http_status=result.http_status,
            fetched_count=result.fetched_count,
            started_at=started_at,
            credits_used=result.credits_used,
            error_message=result.error_message,
        )
        repo.log_search_history(
            query_label=query.label(),
            query_params=query.to_dict(),
            total_hits=result.total_hits,
            fetched_count=result.fetched_count,
            status=result.status,
            error_message=result.error_message,
        )

        if result.status == "error":
            st.error(f"{t('search_api_error', lang=lang)}\n\n{result.error_message}")
            return

        if result.status == "empty":
            st.warning(t("search_zero_results", lang=lang))
            return

        # Parse & persist atomically via UPSERT (reset previous works only after fetch succeeded)
        parsed = parse_openalex_works(result.works)
        if replace_prev:
            repo.clear_works_data()
        saved_counts = repo.upsert_parsed_works(parsed)
        if save_kw and keyword.strip():
            repo.register_keyword(keyword.strip(), filter_params=query.to_dict())

        if result.from_cache:
            st.info(t("cache_hit_notice", lang=lang))

        st.success(
            (
                f"取得完了: 総ヒット {result.total_hits:,} 件中 {result.fetched_count:,} 件を取得し、"
                f"論文 {saved_counts['works']:,} 件・著者リンク {saved_counts['authors']:,} 件を SQLite へ保存しました。"
            )
            if lang == "ja"
            else (
                f"Completed: fetched {result.fetched_count:,} of {result.total_hits:,} total hits "
                f"and upserted {saved_counts['works']:,} works into SQLite."
            )
        )

        if result.rate_limit and result.rate_limit.credits_remaining is not None:
            st.caption(
                f"OpenAlex Credits — Remaining: {result.rate_limit.credits_remaining:,} / "
                f"{result.rate_limit.credits_limit or 'N/A'} (this request: {result.credits_used})"
            )

        # Preview & immediate full 66-column CSV/Excel export for fetched works
        preview_rows = flatten_openalex_works_full(result.works)
        st.session_state["acq_last_df"] = pd.DataFrame(preview_rows)

    if "acq_last_df" in st.session_state and not st.session_state["acq_last_df"].empty:
        acq_df = st.session_state["acq_last_df"]
        st.subheader(
            f"抽出結果のダウンロード＆プレビュー（全 {len(acq_df):,} 件）"
            if lang == "ja"
            else f"Download & Preview Extracted Works ({len(acq_df):,} records)"
        )
        render_dataframe_export_buttons(
            acq_df,
            filename_prefix="openalex_acquisition",
            sheet_name="AcquiredWorks",
            lang=lang,
            key_prefix="acq_dl",
        )
        st.dataframe(acq_df.head(50), use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


def render_search_history(repo: ResearchRepository, lang: str) -> None:
    render_page_header(
        "Search History",
        subtitle=(
            "過去の検索条件・ヒット件数・取得ステータス・APIログ履歴"
            if lang == "ja"
            else "Audit log of past search queries, hit counts, statuses, and acquisition logs"
        ),
        badge="Phase 1",
    )

    tab1, tab2 = st.tabs(
        ["検索履歴 / Search History", "API取得ログ / Acquisition Logs"]
    )
    with tab1:
        history = repo.get_search_history(limit=200)
        if not history:
            st.info("検索履歴はまだありません。" if lang == "ja" else "No search history recorded yet.")
        else:
            st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)

    with tab2:
        logs = repo.get_acquisition_logs(limit=200)
        if not logs:
            st.info("取得ログはまだありません。" if lang == "ja" else "No acquisition logs recorded yet.")
        else:
            st.dataframe(pd.DataFrame(logs), use_container_width=True, hide_index=True)


def render_data_cache(cache: SQLiteCache, lang: str) -> None:
    render_page_header(
        "Data Cache",
        subtitle=(
            "SQLite APIレスポンスキャッシュの状況確認とクリア管理（既存論文データは削除されません）"
            if lang == "ja"
            else "Inspect and manage SQLite API response cache (stored works are never deleted)"
        ),
        badge="Phase 1",
    )

    stats = cache.stats()
    c1, c2, c3 = st.columns(3)
    with c1:
        render_kpi_card("総キャッシュ数 / Total", f"{stats['total']:,}")
    with c2:
        render_kpi_card("有効 / Active", f"{stats['active']:,}")
    with c3:
        render_kpi_card("期限切れ / Expired", f"{stats['expired']:,}")

    st.markdown("<br>", unsafe_allow_html=True)
    b1, b2 = st.columns(2)
    with b1:
        if st.button("期限切れキャッシュを削除 / Purge Expired", use_container_width=True):
            removed = cache.purge_expired()
            st.success(f"Removed {removed} expired cache entries.")
            st.rerun()
    with b2:
        if st.button("全キャッシュをクリア / Clear All Cache", type="secondary", use_container_width=True):
            removed = cache.clear_all()
            st.success(f"Cleared {removed} cache entries.")
            st.rerun()

    if stats["entries"]:
        st.subheader("キャッシュ一覧（最新100件）" if lang == "ja" else "Cache Entries (Latest 100)")
        st.dataframe(pd.DataFrame(stats["entries"]), use_container_width=True, hide_index=True)
    else:
        st.info("キャッシュは空です。" if lang == "ja" else "Cache is currently empty.")

    st.divider()
    st.subheader("保存済み論文データの整理・リセット / Stored Works Maintenance")
    repo_maint = ResearchRepository()
    m1, m2 = st.columns(2)
    with m1:
        if st.button(
            "登録済みジャーナル以外の論文を削除 / Delete Unregistered Works",
            use_container_width=True,
        ):
            removed = repo_maint.delete_unregistered_works()
            st.success(f"登録済みジャーナル以外の論文 {removed:,} 件を削除しました。")
            st.rerun()
    with m2:
        if st.button(
            "保存済み論文データをすべてリセット / Reset All Stored Works",
            type="secondary",
            use_container_width=True,
        ):
            removed = repo_maint.clear_works_data()
            st.success(f"保存済み論文データ {removed:,} 件をリセットしました（ジャーナル登録・検索履歴は保持）。")
            st.rerun()


def render_export_center(repo: ResearchRepository, lang: str) -> None:
    render_page_header(
        "Export Center",
        subtitle=(
            "SQLite に保存済みの論文データを CSV / Excel (Openpyxl) 形式で出力します（PDFレポートは Phase 6 で拡充）"
            if lang == "ja"
            else "Export stored works to CSV or Excel (Openpyxl); PDF Strategy Report arrives in Phase 6"
        ),
        badge="Phase 1",
    )

    col1, col2, col3, col4, col5 = st.columns([2, 1, 1, 1.3, 1])
    with col1:
        kw = st.text_input("絞り込みキーワード / Filter Keyword", value="")
    with col2:
        y_start = st.number_input("開始年 / Start Year", min_value=1900, max_value=2030, value=2000)
    with col3:
        y_end = st.number_input(
            "終了年 / End Year",
            min_value=1900,
            max_value=2030,
            value=datetime.now(timezone.utc).year,
        )
    with col4:
        exp_type = st.selectbox(
            "論文種別 / Work Type",
            options=[""] + OPENALEX_WORK_TYPES,
            format_func=lambda v: ("すべて / All" if lang == "ja" else "All Types") if v == "" else v,
            key="exp_wt",
        )
    with col5:
        st.markdown("<br>", unsafe_allow_html=True)
        oa_only = st.checkbox("OAのみ / OA Only", value=False)

    raw_list = repo.query_works_raw(
        keyword=kw.strip() or None,
        year_start=int(y_start),
        year_end=int(y_end),
        work_type=exp_type or None,
        oa_only=oa_only,
        limit=50000,
    )
    rows = flatten_openalex_works_full(raw_list) if raw_list else []

    st.caption(
        f"出力対象: {len(rows):,} 件 × {len(rows[0]) if rows else 0} 列（OpenAlex 全書誌項目・欠損値含む）"
        if lang == "ja"
        else f"Matching records: {len(rows):,} × {len(rows[0]) if rows else 0} columns (complete OpenAlex metadata)"
    )

    if not rows:
        st.info(t("no_data_yet", lang=lang))
        return

    st.dataframe(pd.DataFrame(rows[:100]), use_container_width=True, hide_index=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    d1, d2 = st.columns(2)
    with d1:
        csv_bytes = records_to_csv_bytes(rows)
        st.download_button(
            label="CSV ダウンロード / Download CSV",
            data=csv_bytes,
            file_name=f"openalex_works_{timestamp}.csv",
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )
    with d2:
        excel_bytes = records_to_excel_bytes({"Works": rows})
        st.download_button(
            label="Excel (.xlsx) ダウンロード / Download Excel",
            data=excel_bytes,
            file_name=f"openalex_works_{timestamp}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )


def render_api_settings(settings: AppSettings, lang: str) -> None:
    render_page_header(
        "API Settings",
        subtitle=(
            "OpenAlex APIキー・連絡先メール（Polite Pool）・キャッシュ有効期限の管理および接続テスト"
            if lang == "ja"
            else "Manage OpenAlex API key, polite-pool email, cache TTL, and test live connectivity"
        ),
        badge="Phase 1",
    )

    if st.session_state.get("api_settings_saved_msg"):
        st.success(st.session_state.pop("api_settings_saved_msg"))

    if settings.has_api_key:
        st.info(
            f"現在の設定: OpenAlex APIキー設定済み（`{settings.masked_api_key()}`） / "
            f"デフォルト最大取得件数: **{settings.default_max_records:,} 件**"
            if lang == "ja"
            else f"Current: OpenAlex API Key configured (`{settings.masked_api_key()}`) / Default Max Records: **{settings.default_max_records:,}**"
        )

    if env_key_source() == "env":
        st.info(
            "現在 `OPENALEX_API_KEY` が環境変数（または `.env`）から読み込まれています。環境変数が優先されます。"
            if lang == "ja"
            else "`OPENALEX_API_KEY` is currently loaded from environment variables (`.env`), which take precedence over local UI settings."
        )

    with st.form("api_settings_form"):
        new_api_key = st.text_input(
            "OpenAlex API Key",
            value=settings.openalex_api_key,
            type="password",
            help="https://openalex.org の Settings → API key で無料発行できます。",
        )
        new_mailto = st.text_input(
            "Polite Pool Email (mailto, optional)",
            value=settings.openalex_mailto,
            placeholder="researcher@example.org",
        )
        c1, c2 = st.columns(2)
        with c1:
            new_ttl = st.number_input(
                "キャッシュ有効期限（時間） / Cache TTL (hours)",
                min_value=1,
                max_value=720,
                value=settings.cache_ttl_hours,
                step=1,
            )
        with c2:
            displayed_default_max = (
                10000
                if (settings.has_api_key and settings.default_max_records <= 200)
                else min(20000, settings.default_max_records)
            )
            new_max = st.number_input(
                "デフォルト最大取得件数 / Default Max Records",
                min_value=10,
                max_value=20000,
                value=displayed_default_max,
                step=500,
            )

        save_btn = st.form_submit_button("設定を保存 / Save Settings", type="primary")

    if save_btn:
        cleaned_key = new_api_key.strip()
        effective_max = int(new_max)
        # If API key was newly configured while max records was still at the 200 no-key default, upgrade to 10,000
        if cleaned_key and not settings.has_api_key and effective_max <= 200:
            effective_max = 10000

        updated = AppSettings(
            openalex_api_key=cleaned_key,
            openalex_mailto=new_mailto.strip(),
            cache_ttl_hours=int(new_ttl),
            default_max_records=effective_max,
            language=settings.language,
        )
        save_settings(updated)
        # Reset cached widget values on Dashboard so the new default applies immediately
        for k in ("dj_max", "dk_max", "da_max"):
            st.session_state.pop(k, None)
        st.session_state["api_settings_saved_msg"] = (
            f"設定を保存しました！（デフォルト最大取得件数: {effective_max:,} 件）"
            if lang == "ja"
            else f"Settings saved! (Default Max Records: {effective_max:,})"
        )
        st.rerun()

    st.divider()
    st.subheader("OpenAlex API 接続テスト & クレジット確認" if lang == "ja" else "OpenAlex Connectivity & Credit Check")

    if st.button("接続テストを実行 / Test Connection", use_container_width=False):
        test_client = OpenAlexClient(settings=settings, cache=None)
        with st.spinner("Testing OpenAlex API..."):
            res = test_client.test_connection()
        if res["ok"]:
            st.success(
                f"接続成功 (HTTP {res['http_status']}) — OpenAlex 総登録論文数: {res['total_openalex_works']:,}"
                if lang == "ja"
                else f"Connected (HTTP {res['http_status']}) — Total OpenAlex works: {res['total_openalex_works']:,}"
            )
            rl = res.get("rate_limit")
            if rl and (rl.credits_limit is not None or rl.credits_remaining is not None):
                r1, r2, r3 = st.columns(3)
                with r1:
                    render_kpi_card("Daily Limit", f"{rl.credits_limit:,}" if rl.credits_limit is not None else "N/A")
                with r2:
                    render_kpi_card("Remaining", f"{rl.credits_remaining:,}" if rl.credits_remaining is not None else "N/A")
                with r3:
                    render_kpi_card(
                        "Resets In (s)",
                        f"{rl.resets_in_seconds:,}" if rl.resets_in_seconds is not None else "N/A",
                    )
        else:
            st.error(f"接続失敗: {res['error']}" if lang == "ja" else f"Connection failed: {res['error']}")
