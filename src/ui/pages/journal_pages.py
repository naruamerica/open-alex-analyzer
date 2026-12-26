"""01. Journal Intelligence pages (Phase 3): Analysis, Benchmarking, Topic Positioning, Citation Flow."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.analytics.journal import JournalAnalyzer
from src.config.i18n import t
from src.config.theme import BLUE_ACCENT, NAVY_PRIMARY, PLOTLY_COLORS
from src.database.repository import ResearchRepository, utc_now_iso
from src.datasource.base import SearchQuery
from src.datasource.openalex_client import OpenAlexClient
from src.datasource.openalex_parser import parse_openalex_works
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_metric_definitions,
    render_page_header,
)


def _render_journal_registry_panel(
    analyzer: JournalAnalyzer,
    repo: ResearchRepository,
    journals_df: pd.DataFrame,
    lang: str,
    client: OpenAlexClient | None = None,
) -> None:
    """Allow users to add any journal from OpenAlex, change roles, or remove registered journals."""
    with st.expander(
        "比較対象ジャーナルの追加・区分変更・削除（Journal Registry）"
        if lang == "ja"
        else "Add, Edit Role, or Remove Registered Journals (Journal Registry)",
        expanded=False,
    ):
        reg_df = analyzer.list_registered_journals()
        if not reg_df.empty:
            st.markdown("**現在の登録ジャーナル一覧 / Current Registered Journals**")
            st.dataframe(
                reg_df[["display_name", "issn_l", "role", "group_name", "stored_works"]],
                use_container_width=True,
                hide_index=True,
            )

            # Role change & Delete controls
            st.markdown("**登録済みジャーナルの区分変更・削除 / Edit Role or Delete**")
            e1, e2, e3, e4 = st.columns([3, 1.2, 1.2, 1.2])
            with e1:
                reg_labels = [
                    f"{r['display_name']} [{r['role']}] ({r['issn_l'] or str(r['source_id']).split('/')[-1]})"
                    for _, r in reg_df.iterrows()
                ]
                edit_idx = st.selectbox(
                    "操作対象を選択 / Select Registered Journal",
                    options=range(len(reg_labels)),
                    format_func=lambda i: reg_labels[i],
                    key="reg_edit_sel",
                )
            with e2:
                new_role = st.selectbox(
                    "新しい区分 / Role",
                    options=["own", "competitor", "watch"],
                    key="reg_edit_role",
                )
            with e3:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("区分を更新 / Update", key="reg_upd_btn", use_container_width=True):
                    row = reg_df.iloc[edit_idx]
                    repo.register_journal(
                        source_id=str(row["source_id"]),
                        display_name=str(row["display_name"]),
                        issn_l=row["issn_l"] if pd.notna(row["issn_l"]) else None,
                        role=new_role,
                        group_name=row["group_name"] if pd.notna(row["group_name"]) else None,
                        preserve_role=False,
                    )
                    st.success(f"更新しました: {row['display_name']} → {new_role}")
                    st.rerun()
            with e4:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("登録から削除 / Delete", key="reg_del_btn", type="secondary", use_container_width=True):
                    row = reg_df.iloc[edit_idx]
                    analyzer.remove_registered_journal(str(row["source_id"]))
                    st.success(f"削除しました: {row['display_name']}")
                    st.rerun()

        st.divider()

        # Add ANY new journal directly via OpenAlex search (e.g. domestic subspecialty English journals)
        if client is not None:
            st.markdown(
                "**OpenAlex から新しい比較対象ジャーナルを検索して追加（国内サブスペシャリティ英文誌など）**"
                if lang == "ja"
                else "**Search OpenAlex to Add New Journals**"
            )
            with st.form("reg_oa_lookup_form"):
                s1, s2 = st.columns([4, 1.3])
                with s1:
                    oa_j_q = st.text_input(
                        "追加したいジャーナル名 または ISSN",
                        placeholder="例: Circulation Journal / Journal of Gastroenterology / Respiratory Investigation",
                    )
                with s2:
                    st.markdown("<br>", unsafe_allow_html=True)
                    oa_lookup_btn = st.form_submit_button("OpenAlex 検索", use_container_width=True)
            if oa_lookup_btn and oa_j_q.strip():
                try:
                    with st.spinner("OpenAlex から検索中..."):
                        st.session_state["reg_oa_cands"] = client.lookup_sources(
                            oa_j_q.strip(), per_page=15, use_cache=True
                        )
                except Exception as exc:
                    st.error(f"検索エラー: {exc}")

            oa_cands = st.session_state.get("reg_oa_cands") or []
            if oa_cands:
                a1, a2, a3, a4 = st.columns([3.5, 1.1, 1.2, 1.2])
                with a1:
                    oa_labels = [
                        f"{c.get('display_name')} | ISSN-L: {c.get('issn_l') or 'N/A'} | "
                        f"{c.get('host_organization_name') or 'N/A'} ({c.get('works_count', 0):,} works)"
                        for c in oa_cands
                    ]
                    add_idx = st.selectbox(
                        "追加するジャーナル候補を選択",
                        options=range(len(oa_labels)),
                        format_func=lambda i: oa_labels[i],
                        key="reg_oa_cand_sel",
                    )
                with a2:
                    add_role = st.selectbox(
                        "区分 / Role",
                        options=["watch", "competitor", "own"],
                        key="reg_oa_role",
                    )
                with a3:
                    add_grp = st.text_input("グループ", value="Subspecialty", key="reg_oa_grp")
                with a4:
                    st.markdown("<br>", unsafe_allow_html=True)
                    if st.button("リストに追加 / Add", key="reg_oa_add_btn", type="primary", use_container_width=True):
                        c = oa_cands[add_idx]
                        repo.register_journal(
                            source_id=str(c["id"]),
                            display_name=str(c.get("display_name") or ""),
                            issn_l=c.get("issn_l"),
                            role=add_role,
                            group_name=add_grp.strip() or None,
                            preserve_role=False,
                        )
                        st.success(f"追加しました: {c.get('display_name')} ({add_role})")
                        st.rerun()

        elif not journals_df.empty:
            c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
            with c1:
                opts = [
                    f"{r['journal_name']} ({r['issn_l'] or r['source_id'].split('/')[-1]})"
                    for _, r in journals_df.iterrows()
                ]
                idx = st.selectbox(
                    "登録するジャーナル / Journal to Register",
                    options=range(len(opts)),
                    format_func=lambda i: opts[i],
                    key="reg_j_select",
                )
            with c2:
                role = st.selectbox(
                    "区分 / Role",
                    options=["own", "competitor", "watch"],
                    key="reg_j_role",
                )
            with c3:
                group_name = st.text_input("グループ / Group", value="Default", key="reg_j_grp")
            with c4:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("登録 / Register", key="reg_j_btn", use_container_width=True):
                    row = journals_df.iloc[idx]
                    repo.register_journal(
                        source_id=str(row["source_id"]),
                        display_name=str(row["journal_name"]),
                        issn_l=row["issn_l"] if pd.notna(row["issn_l"]) else None,
                        role=role,
                        group_name=group_name.strip() or None,
                        preserve_role=False,
                    )
                    st.success(f"Registered: {row['journal_name']} ({role})")
                    st.rerun()


@st.dialog("国際共著論文一覧 / International Co-authored Works", width="large")
def _show_intl_works_dialog(journal_name: str, intl_df: pd.DataFrame, lang: str) -> None:
    st.caption(
        f"**{journal_name}** の国際共著論文（2か国以上の所属機関を含む論文）：**{len(intl_df):,} 件**"
        if lang == "ja"
        else f"International co-authored works (≥2 countries) in **{journal_name}**: **{len(intl_df):,}**"
    )
    if intl_df.empty:
        st.info("該当する国際共著論文がありません。" if lang == "ja" else "No international co-authored works found.")
        return

    cols = [
        c
        for c in [
            "title",
            "publication_year",
            "countries",
            "country_count",
            "cited_by_count",
            "fwci",
            "type",
            "doi",
        ]
        if c in intl_df.columns
    ]
    disp = intl_df[cols].rename(
        columns={
            "title": "タイトル" if lang == "ja" else "Title",
            "publication_year": "出版年" if lang == "ja" else "Year",
            "countries": "参加国" if lang == "ja" else "Countries",
            "country_count": "国数" if lang == "ja" else "# Countries",
            "cited_by_count": "被引用数" if lang == "ja" else "Citations",
            "fwci": "FWCI",
            "type": "種別" if lang == "ja" else "Type",
            "doi": "DOI",
        }
    )
    st.dataframe(disp, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(disp, "intl_coauthored_works", "IntlCoauth", lang, "ja_intl_dlg")


# ==============================================================================
# 4-2. Journal Analysis
# ==============================================================================
def render_journal_analysis(
    analyzer: JournalAnalyzer,
    repo: ResearchRepository,
    lang: str,
    client: OpenAlexClient | None = None,
) -> None:
    render_page_header(
        "Journal Analysis",
        subtitle=(
            "特定ジャーナルの年別出版実績・被引用・論文種別・研究トピック・国際共著・OA割合の経年分析"
            if lang == "ja"
            else "Single-journal publication performance, citations, topics, international co-authorship, and OA trends"
        ),
        badge="Phase 3",
    )

    c_search, c_ys, c_ye = st.columns([2, 1, 1])
    with c_search:
        search_text = st.text_input(
            "ジャーナル名・ISSN・OpenAlex Source ID で絞り込み / Filter by Journal Name, ISSN, or Source ID",
            placeholder="e.g. Nature, 0028-4793, S137773608",
        )
    with c_ys:
        year_start = st.number_input("開始年 / Start Year", 1900, 2030, 2015, key="ja_ys")
    with c_ye:
        year_end = st.number_input(
            "終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="ja_ye"
        )

    journals_df = analyzer.list_available_journals(search_text=search_text)
    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    _render_journal_registry_panel(analyzer, repo, journals_df, lang, client=client)

    options = [
        f"{r['journal_name']} ({r['issn_l'] or r['source_id'].split('/')[-1]}) — {r['stored_works']} works"
        for _, r in journals_df.iterrows()
    ]
    sel_idx = st.selectbox(
        "分析対象ジャーナルを選択 / Select Journal",
        options=range(len(options)),
        format_func=lambda i: options[i],
    )
    source_id = str(journals_df.iloc[sel_idx]["source_id"])

    res = analyzer.analyze_journal(source_id, year_start=int(year_start), year_end=int(year_end))
    if not res or res["works"].empty:
        st.warning("指定された出版年範囲に該当する論文がありません。" if lang == "ja" else "No works found in the selected year range.")
        return

    src = res["source"]
    st.caption(
        f"OpenAlex Source ID: `{src['id']}` | ISSN-L: `{src.get('issn_l') or 'N/A'}` | "
        f"Publisher: {src.get('host_organization_name') or 'N/A'} | Period: {year_start}–{year_end}"
    )

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card("掲載論文数" if lang == "ja" else "Works", f"{res['works_count']:,}")
    with k2:
        render_kpi_card("総被引用数" if lang == "ja" else "Total Citations", f"{res['total_citations']:,}")
    with k3:
        render_kpi_card(
            "平均 / 中央値被引用" if lang == "ja" else "Mean / Median Cites",
            f"{res['avg_citations']:.1f} / {res['median_citations']:.1f}",
        )
    with k4:
        render_kpi_card(
            "国際共著割合" if lang == "ja" else "Intl. Co-authorship",
            f"{res['intl_collab_rate']:.1f}%",
            subtext=f"{res['intl_collab_works']:,} works",
        )
        if res["intl_collab_works"] > 0:
            if st.button(
                f"該当論文を表示 ({res['intl_collab_works']}件)"
                if lang == "ja"
                else f"View Works ({res['intl_collab_works']})",
                key="btn_show_intl_works",
                use_container_width=True,
            ):
                _show_intl_works_dialog(
                    src.get("display_name") or "",
                    res.get("intl_works_df", pd.DataFrame()),
                    lang,
                )
    with k5:
        fwci_txt = f"FWCI: {res['avg_fwci']:.2f}" if res["avg_fwci"] is not None else "FWCI: N/A"
        render_kpi_card("Open Access 割合" if lang == "ja" else "OA Rate", f"{res['oa_rate']:.1f}%", subtext=fwci_txt)

    st.markdown("<br>", unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("年別論文数・OA割合推移" if lang == "ja" else "Yearly Output & OA Trend")
        if not res["yearly"].empty:
            fig_y = px.bar(
                res["yearly"],
                x="publication_year",
                y="works_count",
                text="works_count",
                color_discrete_sequence=[NAVY_PRIMARY],
                labels={"publication_year": "Year", "works_count": "Works"},
            )
            fig_y.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_y, use_container_width=True)
    with c2:
        st.subheader("論文種別構成 / Document Types")
        if not res["by_type"].empty:
            fig_t = px.pie(
                res["by_type"],
                names="work_type",
                values="works_count",
                color_discrete_sequence=PLOTLY_COLORS,
                hole=0.4,
            )
            fig_t.update_layout(height=320, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_t, use_container_width=True)

    t1, t2, t3, t4, t5 = st.tabs(
        [
            "研究トピック構成 / Topics",
            "国別著者構成 / Countries",
            "所属機関別構成 / Institutions",
            "OAステータス / OA Breakdown",
            "被引用上位論文 / Top Cited Works",
        ]
    )
    with t1:
        if not res["topics"].empty:
            fig_tp = px.bar(
                res["topics"].head(12).sort_values("works_count", ascending=True),
                x="works_count",
                y="topic_name",
                orientation="h",
                color_discrete_sequence=[BLUE_ACCENT],
            )
            fig_tp.update_layout(height=340, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_tp, use_container_width=True)
        st.dataframe(res["topics"], use_container_width=True, hide_index=True)
    with t2:
        st.dataframe(res["countries"], use_container_width=True, hide_index=True)
    with t3:
        st.dataframe(res["institutions"], use_container_width=True, hide_index=True)
    with t4:
        st.dataframe(res["by_oa"], use_container_width=True, hide_index=True)
    with t5:
        top_w = res["works"]
        st.dataframe(top_w, use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(top_w, "journal_top_works", "JournalWorks", lang, "ja_works")

    render_metric_definitions(lang)


def _default_registered_labels(
    journals_df: pd.DataFrame, label_to_id: dict[str, str], max_fallback: int = 6
) -> list[str]:
    """Include all registered journals (own, competitor, and watch) by default."""
    if "registry_role" in journals_df.columns:
        reg_ids = set(
            journals_df[journals_df["registry_role"].isin(["own", "competitor", "watch"])]["source_id"].tolist()
        )
        matched = [lbl for lbl, sid in label_to_id.items() if sid in reg_ids]
        if matched:
            return matched
    return list(label_to_id.keys())[: min(max_fallback, len(label_to_id))]


# ==============================================================================
# 4-3. Journal Benchmarking
# ==============================================================================
def render_journal_benchmarking(
    analyzer: JournalAnalyzer,
    repo: ResearchRepository,
    lang: str,
    client: OpenAlexClient | None = None,
) -> None:
    render_page_header(
        "Journal Benchmarking",
        subtitle=(
            "複数ジャーナルを同一出版年・同一分野の条件を揃えて多角的に比較（総被引用数のみに依存しない評価）"
            if lang == "ja"
            else "Multi-journal cohort-aware comparison across output, citations, FWCI, OA, and international collaboration"
        ),
        badge="Phase 3",
    )

    journals_df = analyzer.list_available_journals()
    reg_df = analyzer.list_registered_journals()

    # Batch-fetch panel for registered journals (own + competitors) over the exact same period
    if client is not None and not reg_df.empty:
        with st.container(border=True):
            st.markdown(
                "#### 登録済みジャーナル（自誌・競合誌）を同一期間で一括取得"
                if lang == "ja"
                else "#### Batch Sync Registered Journals (Same Period)"
            )
            st.caption(
                "公平な比較を行うため、登録済みの自誌・競合誌すべてについて同一出版年範囲の論文を OpenAlex から一括取得します。"
                if lang == "ja"
                else "Fetch works for all registered own & competitor journals over the exact same publication year window."
            )
            st.dataframe(
                reg_df[["display_name", "issn_l", "role", "stored_works"]],
                use_container_width=True,
                hide_index=True,
            )
            with st.form("batch_sync_journals_form"):
                b1, b2, b3, b4 = st.columns([1, 1, 1, 1.8])
                with b1:
                    sync_ys = st.number_input("取得開始年", 1900, 2030, 2023, key="bs_ys")
                with b2:
                    sync_ye = st.number_input("取得終了年", 1900, 2030, 2025, key="bs_ye")
                with b3:
                    sync_max = st.number_input(
                        "1誌あたり上限",
                        100,
                        20000,
                        10000 if client.settings.has_api_key else 200,
                        step=500,
                        key="bs_max",
                    )
                with b4:
                    st.markdown("<br>", unsafe_allow_html=True)
                    sync_btn = st.form_submit_button(
                        "全登録誌を同一期間で一括取得 / Sync All",
                        type="primary",
                        use_container_width=True,
                    )
                sync_replace = st.checkbox(
                    "取得成功時に前回の論文データをリセットして入れ替える（登録誌4誌だけのクリーンなデータにする）"
                    if lang == "ja"
                    else "Replace previous works with this synchronized peer batch on success",
                    value=True,
                    key="bs_replace",
                )

            if sync_btn:
                if sync_ys > sync_ye:
                    st.error("開始年は終了年以下にしてください。")
                else:
                    overall_prog = st.progress(0.0)
                    status_box = st.empty()
                    summary_msgs = []
                    fetched_batches: list[list[dict]] = []
                    total_j = len(reg_df)
                    for idx, (_, jrow) in enumerate(reg_df.iterrows(), start=1):
                        sid = str(jrow["source_id"])
                        jname = str(jrow["display_name"])
                        status_box.info(f"[{idx}/{total_j}] {jname} ({sync_ys}–{sync_ye}) を取得中...")
                        started = utc_now_iso()
                        q = SearchQuery(
                            source_id=sid,
                            year_start=int(sync_ys),
                            year_end=int(sync_ye),
                            sort="publication_date:desc",
                            max_records=int(sync_max),
                            per_page=200 if int(sync_max) > 100 else int(sync_max),
                        )
                        res = client.search_works(q, use_cache=True)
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
                            parsed_batch = parse_openalex_works(res.works)
                            fetched_batches.append(parsed_batch)
                            summary_msgs.append(f"✅ {jname}: {len(parsed_batch):,} / {res.total_hits:,} 件")
                        elif res.status == "empty":
                            summary_msgs.append(f"⚠️ {jname}: 0 件")
                        else:
                            summary_msgs.append(f"❌ {jname}: {res.error_message}")
                        overall_prog.progress(idx / total_j)
                    status_box.empty()
                    overall_prog.empty()
                    if fetched_batches:
                        if sync_replace:
                            repo.clear_works_data()
                        for batch in fetched_batches:
                            repo.upsert_parsed_works(batch)
                    st.success("一括取得完了:\n\n" + "\n".join(summary_msgs))
                    st.rerun()

    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    _render_journal_registry_panel(analyzer, repo, journals_df, lang, client=client)

    label_to_id = {
        f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
        for _, r in journals_df.iterrows()
    }
    all_labels = list(label_to_id.keys())
    default_sel = _default_registered_labels(journals_df, label_to_id, max_fallback=4)

    selected_labels = st.multiselect(
        "比較対象ジャーナルを選択（複数可） / Select Journals to Benchmark",
        options=all_labels,
        default=default_sel,
    )
    source_ids = [label_to_id[lbl] for lbl in selected_labels]
    if not source_ids:
        st.warning("比較対象ジャーナルを1誌以上選択してください。" if lang == "ja" else "Select at least one journal.")
        return

    c1, c2, c3 = st.columns([1, 1, 2])
    with c1:
        y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2020, key="jb_ys")
    with c2:
        y_end = st.number_input("終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="jb_ye")
    with c3:
        fields = [""] + analyzer.list_fields_for_journals(source_ids)
        sel_field = st.selectbox(
            "同一分野で絞り込み（任意） / Align by Research Field (Optional)",
            options=fields,
            format_func=lambda x: "全分野 / All Fields" if x == "" else x,
        )

    st.info(
        (
            "比較上の注意: ジャーナル規模や発行年・分野構成により総被引用数は大きく異なります。"
            "平均／中央値被引用数・**OpenAlex FWCI**・**Top 10% 割合**・**国際共著割合**・**OA割合**を併せて比較してください。"
        )
        if lang == "ja"
        else (
            "Benchmarking Note: Do not judge journals solely by raw total citations. "
            "Compare cohort-aligned Mean/Median Citations, OpenAlex FWCI, Top 10% Rate, International Co-authorship, and OA Rate."
        )
    )

    res = analyzer.benchmark_journals(
        source_ids=source_ids,
        year_start=int(y_start),
        year_end=int(y_end),
        field_name=sel_field or None,
    )
    summary_df = res["summary"]
    if summary_df.empty:
        st.warning("指定条件に該当する論文がありません。" if lang == "ja" else "No matching works for selected criteria.")
        return

    st.subheader("ジャーナル比較サマリー / Benchmark Summary")
    st.dataframe(summary_df, use_container_width=True, hide_index=True)
    render_dataframe_export_buttons(summary_df, "journal_benchmark", "Benchmark", lang, "jb_sum")

    col_l, col_r = st.columns(2)
    with col_l:
        st.subheader("年別論文数推移 / Yearly Output")
        if not res["yearly"].empty:
            fig_w = px.line(
                res["yearly"],
                x="publication_year",
                y="works_count",
                color="journal_name",
                markers=True,
                color_discrete_sequence=PLOTLY_COLORS,
            )
            fig_w.update_layout(height=340, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_w, use_container_width=True)
    with col_r:
        st.subheader("年別平均被引用数推移 / Yearly Avg Citations")
        if not res["yearly"].empty:
            fig_c = px.line(
                res["yearly"],
                x="publication_year",
                y="avg_citations",
                color="journal_name",
                markers=True,
                color_discrete_sequence=PLOTLY_COLORS,
            )
            fig_c.update_layout(height=340, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_c, use_container_width=True)

    t1, t2 = st.tabs(["著者の国別構成 / Author Country Mix", "主要研究機関 / Top Institutions"])
    with t1:
        st.dataframe(res["country_mix"], use_container_width=True, hide_index=True)
    with t2:
        st.dataframe(res["top_institutions"].head(100), use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-4. Journal Topic Positioning
# ==============================================================================
def render_journal_topic_positioning(analyzer: JournalAnalyzer, lang: str) -> None:
    render_page_header(
        "Journal Topic Positioning",
        subtitle=(
            "ジャーナル別 Topic 構成・共通テーマ・固有テーマ・年次別変化をヒートマップと積み上げ棒グラフで可視化"
            if lang == "ja"
            else "Compare journal topic profiles, shared vs. unique themes, and yearly shifts via heatmaps and stacked bars"
        ),
        badge="Phase 3",
    )

    journals_df = analyzer.list_available_journals()
    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    label_to_id = {
        f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
        for _, r in journals_df.iterrows()
    }
    all_labels = list(label_to_id.keys())
    selected_labels = st.multiselect(
        "比較ジャーナルを選択 / Select Journals",
        options=all_labels,
        default=_default_registered_labels(journals_df, label_to_id, max_fallback=5),
        key="jtp_sel",
    )
    source_ids = [label_to_id[lbl] for lbl in selected_labels]
    if not source_ids:
        return

    c1, c2, c3 = st.columns(3)
    with c1:
        y_start = st.number_input("開始年 / Start Year", 1900, 2030, 2020, key="jtp_ys")
    with c2:
        y_end = st.number_input("終了年 / End Year", 1900, 2030, datetime.now(timezone.utc).year, key="jtp_ye")
    with c3:
        top_n = st.slider("表示 Topic 上位数 / Top N Topics", 5, 30, 15)

    res = analyzer.get_topic_positioning(source_ids, int(y_start), int(y_end), top_n_topics=top_n)
    matrix_pct = res.get("matrix_pct", pd.DataFrame())
    if matrix_pct.empty:
        st.warning("トピックデータが見つかりませんでした。" if lang == "ja" else "No topic data found.")
        return

    st.subheader("ジャーナル別 Topic 掲載割合ヒートマップ (%) / Topic Share Heatmap (%)")
    fig_hm = px.imshow(
        matrix_pct,
        text_auto=".1f",
        aspect="auto",
        color_continuous_scale="Blues",
        labels=dict(x="Journal", y="Primary Topic", color="Share (%)"),
    )
    fig_hm.update_layout(height=max(360, 26 * len(matrix_pct)), margin=dict(l=10, r=10, t=20, b=10))
    st.plotly_chart(fig_hm, use_container_width=True)

    st.subheader("ジャーナル別 Topic 構成（積み上げ棒グラフ） / Topic Composition (Stacked Bar)")
    fig_sb = px.bar(
        res["long_df"],
        x="journal_name",
        y="share_pct",
        color="topic_name",
        color_discrete_sequence=PLOTLY_COLORS,
        labels={"journal_name": "Journal", "share_pct": "Share (%)", "topic_name": "Topic"},
    )
    fig_sb.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
    st.plotly_chart(fig_sb, use_container_width=True)

    t1, t2, t3, t4 = st.tabs(
        [
            "トピック比較表 (%) / Comparison Table",
            "共通研究テーマ / Shared Topics",
            "ジャーナル固有テーマ / Unique Topics",
            "年次別変化 / Yearly Topic Shifts",
        ]
    )
    with t1:
        tbl = matrix_pct.reset_index()
        st.dataframe(tbl, use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(tbl, "journal_topic_positioning", "TopicSharePct", lang, "jtp_tbl")
    with t2:
        st.dataframe(res["shared_topics"], use_container_width=True, hide_index=True)
    with t3:
        st.dataframe(res["unique_topics"], use_container_width=True, hide_index=True)
    with t4:
        yt_df = res["yearly_topics"]
        if yt_df.empty:
            st.info("年次別トピックデータがありません。" if lang == "ja" else "No yearly topic data available.")
        else:
            j_opts = ["全選択ジャーナル合算 / All Selected Journals"] + sorted(
                yt_df["journal_name"].dropna().unique().tolist()
            )
            f1, f2 = st.columns([2, 1])
            with f1:
                sel_j_shift = st.selectbox(
                    "表示対象ジャーナル / Target Journal for Trend View",
                    options=j_opts,
                    key="jtp_shift_j",
                )
            with f2:
                chart_style = st.radio(
                    "推移グラフ形式 / Chart Style",
                    options=["line", "area"],
                    format_func=lambda x: "折れ線 / Line" if x == "line" else "積み上げ面 / Stacked Area",
                    horizontal=True,
                    key="jtp_shift_style",
                )

            if sel_j_shift == j_opts[0]:
                agg_yt = (
                    yt_df.groupby(["publication_year", "topic_name"], as_index=False)["works_count"]
                    .sum()
                    .sort_values("publication_year")
                )
            else:
                agg_yt = (
                    yt_df[yt_df["journal_name"] == sel_j_shift]
                    .groupby(["publication_year", "topic_name"], as_index=False)["works_count"]
                    .sum()
                    .sort_values("publication_year")
                )

            # 1. Interactive Yearly Trend Chart (Line or Stacked Area)
            st.markdown(
                "**1. 研究トピック別の年次推移 / Yearly Trend by Topic**"
                if lang == "ja"
                else "**1. Yearly Trend by Research Topic**"
            )
            if chart_style == "line":
                fig_tr = px.line(
                    agg_yt,
                    x="publication_year",
                    y="works_count",
                    color="topic_name",
                    markers=True,
                    color_discrete_sequence=PLOTLY_COLORS,
                    labels={"publication_year": "出版年 / Year", "works_count": "論文数 / Works", "topic_name": "Topic"},
                )
            else:
                fig_tr = px.area(
                    agg_yt,
                    x="publication_year",
                    y="works_count",
                    color="topic_name",
                    color_discrete_sequence=PLOTLY_COLORS,
                    labels={"publication_year": "出版年 / Year", "works_count": "論文数 / Works", "topic_name": "Topic"},
                )
            fig_tr.update_xaxes(dtick=1)
            fig_tr.update_layout(height=380, margin=dict(l=10, r=10, t=20, b=10), plot_bgcolor="#FFFFFF")
            st.plotly_chart(fig_tr, use_container_width=True)

            # 2. Diverging Bar Chart: Earliest Year vs Latest Year Net Change
            pivot_yt = agg_yt.pivot_table(
                index="topic_name",
                columns="publication_year",
                values="works_count",
                fill_value=0,
            )
            yr_cols = sorted(pivot_yt.columns.tolist())
            if len(yr_cols) >= 2:
                first_yr, last_yr = yr_cols[0], yr_cols[-1]
                pivot_yt["change"] = pivot_yt[last_yr] - pivot_yt[first_yr]
                pivot_yt["direction"] = pivot_yt["change"].apply(
                    lambda d: "増加 / Increased" if d > 0 else ("減少 / Decreased" if d < 0 else "横ばい / Flat")
                )
                delta_df = pivot_yt.reset_index().sort_values("change", ascending=True)

                st.markdown(
                    f"**2. 期間内の増減比較（{first_yr}年 → {last_yr}年 の論文数増減）**"
                    if lang == "ja"
                    else f"**2. Net Change by Topic ({first_yr} → {last_yr})**"
                )
                fig_delta = px.bar(
                    delta_df,
                    x="change",
                    y="topic_name",
                    orientation="h",
                    color="direction",
                    text="change",
                    color_discrete_map={
                        "増加 / Increased": "#2B6CB0",
                        "減少 / Decreased": "#DC2626",
                        "横ばい / Flat": "#94A3B8",
                    },
                    labels={"change": f"増減数 ({last_yr} − {first_yr})", "topic_name": "Topic"},
                )
                fig_delta.add_vline(x=0, line_width=1, line_color="#475569")
                fig_delta.update_layout(
                    height=max(300, 30 * len(delta_df)),
                    margin=dict(l=10, r=10, t=20, b=10),
                    plot_bgcolor="#FFFFFF",
                )
                st.plotly_chart(fig_delta, use_container_width=True)

                # 3. Clean Pivot Table (Topic x Years + Net Change)
                st.markdown("**3. 年次別ピボット集計表 / Yearly Pivot Table**")
                display_pivot = pivot_yt.drop(columns=["direction"]).reset_index().sort_values("change", ascending=False)
                st.dataframe(display_pivot, use_container_width=True, hide_index=True)
                render_dataframe_export_buttons(display_pivot, "yearly_topic_shifts", "YearlyShifts", lang, "jtp_yt")
            else:
                st.dataframe(yt_df, use_container_width=True, hide_index=True)

    render_metric_definitions(lang)


# ==============================================================================
# 4-5. Citation Flow (WoS-style Top Cited & Top Citing Journals)
# ==============================================================================
def render_citation_flow(
    analyzer: JournalAnalyzer,
    lang: str,
    client: OpenAlexClient | None = None,
) -> None:
    render_page_header(
        "Citation Flow",
        subtitle=(
            "WoS (JCR) 形式で、対象ジャーナルが「引用しにいっている上位ジャーナル」と「引用してくれている上位ジャーナル」を引用回数付きで比較"
            if lang == "ja"
            else "WoS-style Top Cited Journals (outgoing references) and Top Citing Journals (incoming citations)"
        ),
    )

    journals_df = analyzer.list_available_journals()
    if journals_df.empty:
        st.info(t("no_data_yet", lang=lang))
        return

    label_to_id = {
        f"{r['journal_name']} ({r['stored_works']} works)": str(r["source_id"])
        for _, r in journals_df.iterrows()
    }
    labels = list(label_to_id.keys())
    own_ids = (
        set(journals_df[journals_df["registry_role"] == "own"]["source_id"].tolist())
        if "registry_role" in journals_df.columns
        else set()
    )
    default_idx = next((i for i, l in enumerate(labels) if label_to_id[l] in own_ids), 0)

    c1, c2, c3, c4 = st.columns([2.5, 1, 1, 1.2])
    with c1:
        sel_lbl = st.selectbox(
            "対象ジャーナルを選択 / Target Journal",
            options=labels,
            index=default_idx,
            key="cf_target_j",
        )
    with c2:
        y_start = st.number_input("出版年（開始）", 1900, 2030, 2023, key="cf_ys")
    with c3:
        y_end = st.number_input("出版年（終了）", 1900, 2030, datetime.now(timezone.utc).year, key="cf_ye")
    with c4:
        top_n = st.selectbox("表示上位誌数 / Top N", options=[10, 15, 20], index=0, key="cf_topn")

    o1, o2, o3 = st.columns([1.5, 1.5, 1.5])
    with o1:
        exclude_self = st.checkbox(
            "自己引用（自誌→自誌）を除外 / Exclude Self-Citations",
            value=False,
            key="cf_ex_self",
        )
    with o2:
        sample_limit = st.selectbox(
            "集計対象論文数（被引用上位から） / Works Sample Size",
            options=[100, 250, 500],
            index=0,
            key="cf_sample",
            help="OpenAlex API へ50件ずつバッチ集計します（2回目以降はキャッシュ利用で高速表示）。",
        )
    with o3:
        run_btn = st.button(
            "引用先・被引用元 上位誌を集計 / Analyze Citation Flow",
            type="primary",
            use_container_width=True,
        )

    target_source_id = label_to_id[sel_lbl]
    state_key = f"cf_profile_{target_source_id}_{y_start}_{y_end}_{sample_limit}_{top_n}_{exclude_self}"

    if run_btn and client is not None:
        ja = analyzer.analyze_journal(target_source_id, year_start=int(y_start), year_end=int(y_end))
        works_df = ja.get("works", pd.DataFrame())
        if works_df.empty:
            st.warning("指定期間の論文がありません。" if lang == "ja" else "No works in selected year range.")
        else:
            target_wids = works_df["id"].head(int(sample_limit)).tolist()
            prog = st.progress(0.0)
            st_txt = st.empty()

            def on_p(done: int, total: int, _p: int) -> None:
                prog.progress(min(1.0, done / max(1, total)))
                st_txt.caption(f"OpenAlex API 集計中... ({done}/{total} batches)")

            prof = client.fetch_journal_citation_profile(
                work_ids=target_wids,
                target_source_id=target_source_id,
                top_n=int(top_n),
                exclude_self=exclude_self,
                batch_size=50,
                use_cache=True,
                progress_callback=on_p,
            )
            prog.empty()
            st_txt.empty()
            if prof.get("error"):
                st.error(f"OpenAlex API エラー: {prof['error']}")
            else:
                st.session_state[state_key] = prof

    prof = st.session_state.get(state_key)
    if prof:
        st.caption(
            f"集計対象: **{sel_lbl.split(' (')[0]}** の {y_start}–{y_end} 年出版論文（被引用上位 **{prof['analyzed_works']:,} 件**）について、"
            f"OpenAlex 全収録誌（3億件超）を対象に集計した結果です。"
            if lang == "ja"
            else f"Analyzed top {prof['analyzed_works']:,} works ({y_start}–{y_end}) against all journals in OpenAlex."
        )

        out_df = pd.DataFrame(prof["outgoing"])
        in_df = pd.DataFrame(prof["incoming"])

        col_l, col_r = st.columns(2)
        with col_l:
            st.subheader(
                f"① 引用しにいっているジャーナル 上位{top_n}誌"
                if lang == "ja"
                else f"1. Top {top_n} Cited Journals (Outgoing References)"
            )
            st.caption(
                "対象ジャーナルの論文が参考文献としてよく引用している雑誌"
                if lang == "ja"
                else "Journals most frequently referenced by the target journal"
            )
            if out_df.empty:
                st.info("該当データがありません。")
            else:
                fig_out = px.bar(
                    out_df.sort_values("citations", ascending=True),
                    x="citations",
                    y="journal_name",
                    orientation="h",
                    text="citations",
                    color_discrete_sequence=[NAVY_PRIMARY],
                    labels={"citations": "引用回数 / Citations", "journal_name": "Journal"},
                )
                fig_out.update_layout(
                    height=max(340, 32 * len(out_df)),
                    margin=dict(l=10, r=20, t=10, b=10),
                    plot_bgcolor="#FFFFFF",
                )
                st.plotly_chart(fig_out, use_container_width=True)
                st.dataframe(
                    out_df[["journal_name", "citations", "is_self_citation"]],
                    use_container_width=True,
                    hide_index=True,
                )
                render_dataframe_export_buttons(out_df, "top_cited_journals_outgoing", "CitedJournals", lang, "cf_out")

        with col_r:
            st.subheader(
                f"② 引用してくれているジャーナル 上位{top_n}誌"
                if lang == "ja"
                else f"2. Top {top_n} Citing Journals (Incoming Citations)"
            )
            st.caption(
                "対象ジャーナルの論文をよく引用してくれている雑誌"
                if lang == "ja"
                else "Journals that most frequently cite the target journal"
            )
            if in_df.empty:
                st.info("該当データがありません。")
            else:
                fig_in = px.bar(
                    in_df.sort_values("citations", ascending=True),
                    x="citations",
                    y="journal_name",
                    orientation="h",
                    text="citations",
                    color_discrete_sequence=[BLUE_ACCENT],
                    labels={"citations": "被引用回数 / Citations", "journal_name": "Journal"},
                )
                fig_in.update_layout(
                    height=max(340, 32 * len(in_df)),
                    margin=dict(l=10, r=20, t=10, b=10),
                    plot_bgcolor="#FFFFFF",
                )
                st.plotly_chart(fig_in, use_container_width=True)
                st.dataframe(
                    in_df[["journal_name", "citations", "is_self_citation"]],
                    use_container_width=True,
                    hide_index=True,
                )
                render_dataframe_export_buttons(in_df, "top_citing_journals_incoming", "CitingJournals", lang, "cf_in")
    else:
        st.info(
            "上の **「引用先・被引用元 上位誌を集計 / Analyze Citation Flow」** ボタンを押すと、OpenAlex 全収録誌を対象に "
            "① 引用しにいっている上位10誌 と ② 引用してくれている上位10誌 を集計して表示します。"
            if lang == "ja"
            else "Click 'Analyze Citation Flow' above to query OpenAlex for Top Cited and Top Citing journals."
        )

    render_metric_definitions(lang)
