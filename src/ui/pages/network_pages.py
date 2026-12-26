"""03. Bibliometric Analysis — Network Pages (Phase 5): Co-authorship & Citation Network."""

from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components

from src.analytics.network import NetworkAnalyzer, render_pyvis_html
from src.config.i18n import t
from src.ui.components import (
    render_dataframe_export_buttons,
    render_kpi_card,
    render_local_filter_bar,
    render_metric_definitions,
    render_page_header,
)


def render_coauthorship_network(analyzer: NetworkAnalyzer, lang: str) -> None:
    render_page_header(
        "Co-authorship Network",
        subtitle=(
            "NetworkX / PyVis による共著ネットワーク可視化・コミュニティ検出・中心性分析（OpenAlex Author ID 基準）"
            if lang == "ja"
            else "Interactive Co-authorship Network with community detection and centrality via NetworkX & PyVis"
        ),
        badge="Phase 5",
    )

    flt = render_local_filter_bar("coauth_net", lang)

    c1, c2, c3 = st.columns(3)
    with c1:
        min_co = st.number_input("最低共著回数 / Min Co-authorships", 1, 50, 1, key="cn_min")
    with c2:
        max_nodes = st.slider("最大表示著者数 / Max Authors", 10, 150, 60, key="cn_max")
    with c3:
        size_by = st.selectbox(
            "ノードサイズ基準 / Node Size Metric",
            options=["works_count", "total_citations"],
            format_func=lambda x: "論文数 / Works Count" if x == "works_count" else "総被引用数 / Total Citations",
        )

    res = analyzer.build_coauthorship_network(
        flt=flt,
        min_coauthorships=int(min_co),
        max_nodes=int(max_nodes),
        size_by=size_by,
    )
    G = res["graph"]

    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("著者ノード数 / Authors", f"{G.number_of_nodes():,}")
    with k2:
        render_kpi_card("共著エッジ数 / Edges", f"{G.number_of_edges():,}")
    with k3:
        render_kpi_card("検出コミュニティ数 / Communities", f"{res['community_count']:,}")

    st.markdown("<br>", unsafe_allow_html=True)

    if G.number_of_nodes() == 0:
        st.info(
            "条件に一致する共著関係がありません。最低共著回数を下げるか、Data Acquisition から論文を追加取得してください。"
            if lang == "ja"
            else t("no_data_yet", lang=lang)
        )
        return

    if res.get("skipped_hyper_works", 0) > 0:
        st.caption(
            f"※ 著者数50名超の大型コンソーシアム論文 {res['skipped_hyper_works']} 件はグラフ描画負荷軽減のためエッジ構築から除外しています。"
        )

    st.subheader("インタラクティブ共著ネットワーク（PyVis）" if lang == "ja" else "Interactive Co-authorship Graph (PyVis)")
    html_str = render_pyvis_html(G, height="560px", directed=False)
    components.html(html_str, height=580, scrolling=True)

    t1, t2 = st.tabs(["中心性分析・コミュニティ一覧 / Centrality & Communities", "共著ペア一覧 / Co-authorship Edges"])
    with t1:
        st.dataframe(res["nodes_df"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["nodes_df"], "coauthorship_nodes", "Authors", lang, "cn_nodes")
    with t2:
        st.dataframe(res["edges_df"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["edges_df"], "coauthorship_edges", "Edges", lang, "cn_edges")

    render_metric_definitions(lang)


def render_citation_network(analyzer: NetworkAnalyzer, lang: str) -> None:
    render_page_header(
        "Citation Network",
        subtitle=(
            "論文間の引用関係を有向ネットワークで可視化し、研究テーマ別色分けと中心的論文（PageRank / In-degree）を抽出"
            if lang == "ja"
            else "Directed paper-to-paper citation network colored by research topic with central paper extraction"
        ),
        badge="Phase 5",
    )

    flt = render_local_filter_bar("cite_net", lang)
    max_nodes = st.slider("最大表示論文数 / Max Paper Nodes", 10, 150, 80, key="ctn_max")

    res = analyzer.build_citation_network(flt=flt, max_nodes=int(max_nodes))
    G = res["graph"]

    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("対象論文ノード数 / Papers", f"{G.number_of_nodes():,}")
    with k2:
        render_kpi_card("論文間引用エッジ数 / Citation Links", f"{G.number_of_edges():,}")
    with k3:
        render_kpi_card("絞り込み対象総論文数 / Filtered Works", f"{res.get('filtered_works_count', 0):,}")

    st.markdown("<br>", unsafe_allow_html=True)

    if G.number_of_nodes() == 0:
        st.info(
            (
                "取得済みデータ内で論文同士の引用リンク（`citations`）が解決されたペアがまだありません。"
                "同一研究テーマ・複数年にわたる論文を「Data Acquisition」で追加取得すると引用ネットワークが構築されます。"
            )
            if lang == "ja"
            else (
                "No internal paper-to-paper citation links found in the current dataset. "
                "Acquire additional works in the same domain across multiple years to populate the citation network."
            )
        )
        return

    st.subheader("インタラクティブ引用ネットワーク（Topic別色分け・PyVis）" if lang == "ja" else "Interactive Citation Network (Colored by Topic)")
    html_str = render_pyvis_html(G, height="560px", directed=True)
    components.html(html_str, height=580, scrolling=True)

    t1, t2 = st.tabs(["中心的論文ランキング / Central Papers", "引用リンク一覧 / Citation Links"])
    with t1:
        st.dataframe(res["nodes_df"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["nodes_df"], "citation_network_nodes", "CentralPapers", lang, "ctn_nodes")
    with t2:
        st.dataframe(res["edges_df"], use_container_width=True, hide_index=True)
        render_dataframe_export_buttons(res["edges_df"], "citation_network_edges", "CitationLinks", lang, "ctn_edges")

    render_metric_definitions(lang)
