"""Research Intelligence Platform — Streamlit Entrypoint (01–06 Menu Structure)."""

from __future__ import annotations

import streamlit as st

from src.analytics.bibliometric import BibliometricAnalyzer
from src.analytics.editorial import EditorialIntelligenceAnalyzer
from src.analytics.journal import JournalAnalyzer
from src.analytics.network import NetworkAnalyzer
from src.analytics.research import ResearchIntelligenceAnalyzer
from src.config.auth import render_logout_sidebar_widget, require_login
from src.config.i18n import t
from src.config.settings import ensure_data_dirs, load_settings, save_settings
from src.config.theme import apply_custom_theme
from src.database.cache import SQLiteCache
from src.database.repository import ResearchRepository
from src.database.schema import init_db
from src.datasource.openalex_client import OpenAlexClient
from src.ui.components import render_planned_feature
from src.ui.pages.bibliometric_pages import (
    render_author_analysis,
    render_citation_analysis,
    render_country_analysis,
    render_institution_analysis,
)
from src.ui.pages.dashboard import render_dashboard
from src.ui.pages.data_mgmt_pages import (
    render_api_settings,
    render_data_acquisition,
    render_data_cache,
    render_export_center,
    render_search_history,
)
from src.ui.pages.editorial_pages import (
    render_author_institution_discovery,
    render_journal_strategy_report,
    render_research_alert,
    render_research_gap_finder,
    render_special_issue_planner,
)
from src.ui.pages.extraction_pages import (
    render_author_extractor,
    render_journal_extractor,
    render_keyword_extractor,
)
from src.ui.pages.journal_pages import (
    render_citation_flow,
    render_journal_analysis,
    render_journal_benchmarking,
    render_journal_topic_positioning,
)
from src.ui.pages.network_pages import (
    render_citation_network,
    render_coauthorship_network,
)
from src.ui.pages.research_pages import (
    render_emerging_research_topics,
    render_hot_paper_finder,
    render_research_trend_detector,
    render_topic_analysis,
)

st.set_page_config(
    page_title="Research Intelligence Platform",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

SECTION_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "Dashboard": (
        "全体の取得データ状況・クイック検索・出版推移・主要トピックのサマリー",
        "Dataset overview, quick search, publication trends, and key topics",
    ),
    "01. Data Extraction & Search": (
        "ジャーナル指定・複数キーワード(AND/OR)・論文種別(全25種)で全書誌項目をExcel/CSV抽出",
        "Extract complete bibliographic columns by journal, boolean keywords, year & work type",
    ),
    "02. Journal Intelligence": (
        "自誌・競合誌の出版実績、ベンチマーク比較、領域ポジショニング、引用フロー分析",
        "Journal performance, competitor benchmarking, topic positioning, and citation flow",
    ),
    "03. Research Intelligence": (
        "注目論文（Hot Papers）、研究トレンド検出、新興研究テーマ、階層別トピック分析",
        "Hot papers, research trend detection, emerging topics, and hierarchical topic analysis",
    ),
    "04. Bibliometric Analysis": (
        "著者・研究機関・国別分析、被引用分析、共著ネットワーク、論文間引用ネットワーク",
        "Author, institution, country, citation metrics, and co-authorship / citation networks",
    ),
    "05. Editorial Intelligence": (
        "研究ギャップ発見、特集企画立案、候補研究者探索、アラート監視、PDF/Excel戦略レポート",
        "Research gaps, special issue planning, researcher discovery, alerts, and strategy reports",
    ),
    "06. Data Management": (
        "詳細条件取得、検索履歴、キャッシュ・DB整理、全項目エクスポート、APIキー設定",
        "Advanced acquisition, search history, cache & reset, full export, and API settings",
    ),
}

MENU_STRUCTURE: dict[str, list[tuple[str, str, str]]] = {
    "Dashboard": [
        (
            "Dashboard",
            "取得済みデータの全体サマリーとクイック検索",
            "Dataset overview and quick search",
        ),
    ],
    "01. Data Extraction & Search": [
        (
            "Journal Data Extractor",
            "ジャーナル名・ISSN・年・論文種別で全書誌項目をExcel/CSV抽出",
            "Extract full bibliographic data by journal/ISSN, years & type",
        ),
        (
            "Keyword & Boolean Search",
            "単体／複数キーワード(AND/OR)・年度・全25論文種別でExcel/CSV抽出",
            "Boolean keyword search with year & all 25 OpenAlex work types",
        ),
        (
            "Author Data Extractor",
            "著者名（Author ID分離）・年度・論文種別で全書誌項目を抽出",
            "Disambiguated author bibliographic extraction",
        ),
    ],
    "02. Journal Intelligence": [
        (
            "Journal Analysis",
            "単一ジャーナルの出版数・被引用・OA・国際共著の経年分析",
            "Single-journal output, citations, OA, and intl. collaboration",
        ),
        (
            "Journal Benchmarking",
            "複数ジャーナルを同一期間で一括取得し、同分野・同年代で比較",
            "Batch sync & multi-journal cohort-aware benchmarking",
        ),
        (
            "Journal Topic Positioning",
            "ジャーナル別の研究テーマ構成・共通／固有領域を可視化",
            "Journal topic heatmap, shared vs. unique themes",
        ),
        (
            "Citation Flow",
            "どのジャーナルがどのジャーナルを引用しているかを可視化",
            "Directed journal-to-journal citation flow (Sankey)",
        ),
    ],
    "03. Research Intelligence": [
        (
            "Hot Paper Finder",
            "総被引用・被引用速度・パーセンタイルから注目論文を抽出",
            "All-time, Recent, and Emerging hot papers",
        ),
        (
            "Research Trend Detector",
            "TF-IDF / NMF / LDA / Burst / Topic変遷で研究動向を分析",
            "Keyword, TF-IDF, NMF, LDA, burst, and topic evolution",
        ),
        (
            "Emerging Research Topics",
            "成長率・研究者／機関拡大・継続性から新興テーマを抽出",
            "Auto-detect fast-growing, sustained emerging topics",
        ),
        (
            "Topic Analysis",
            "Domain→Field→Subfield→Topic 階層別の規模とFWCI分析",
            "Hierarchical OpenAlex taxonomy volume & FWCI",
        ),
    ],
    "04. Bibliometric Analysis": [
        (
            "Author Analysis",
            "Author ID基準で同姓同名を分離した著者別の実績・共著分析",
            "Disambiguated author output, h-index, and co-authors",
        ),
        (
            "Institution Analysis",
            "研究機関別の論文数・国際共同研究割合・共同研究機関を分析",
            "Institution ranking, partners, and intl. collaboration",
        ),
        (
            "Country Analysis",
            "国別の論文数・被引用・国際共同研究（Full/Fractional切替）",
            "Country output & collaborations (Full / Fractional)",
        ),
        (
            "Citation Analysis",
            "被引用分布・FWCI・独自コホート指標・経年被引用推移",
            "Citation distribution, OpenAlex FWCI, and trajectories",
        ),
        (
            "Co-authorship Network",
            "著者間の共著ネットワーク・コミュニティ検出・中心性分析",
            "Interactive author co-authorship graph & communities",
        ),
        (
            "Citation Network",
            "論文間の引用ネットワーク可視化と中心的論文（PageRank）抽出",
            "Directed paper citation graph & central papers",
        ),
    ],
    "05. Editorial Intelligence": [
        (
            "Research Gap Finder",
            "全体・競合誌と自誌を比較し、未カバーの成長領域を発見",
            "Compare target vs. competitors to find uncovered gaps",
        ),
        (
            "Special Issue Planner",
            "新興テーマから特集企画候補と根拠データ・編集候補を提示",
            "Evidence-backed special issue themes & guest editors",
        ),
        (
            "Author & Institution Discovery",
            "特定テーマの有力研究者・機関を招待総説候補として探索",
            "Find active researchers & institutions for outreach",
        ),
        (
            "Research Alert",
            "ウォッチ対象の一括更新と新着論文・被引用急増の検知",
            "Watchlist refresh, new works, and citation movers",
        ),
        (
            "Journal Strategy Report",
            "ジャーナル総合分析レポート（9項目）をPDF・Excel出力",
            "Export 9-section strategy report to PDF & Excel",
        ),
    ],
    "06. Data Management": [
        (
            "Data Acquisition",
            "詳細フィルタ（ISSN・Author/Inst/Topic ID等）で一括取得",
            "Advanced multi-filter OpenAlex acquisition",
        ),
        (
            "Search History",
            "過去の検索条件・ヒット数・API取得ログの履歴確認",
            "Audit log of search queries and API acquisition logs",
        ),
        (
            "Data Cache",
            "SQLiteキャッシュ管理および保存済み論文データのリセット",
            "Manage SQLite API cache and stored works reset",
        ),
        (
            "Export Center",
            "保存済み論文データを全書誌項目付きでExcel / CSV出力",
            "Export stored works with full bibliographic columns",
        ),
        (
            "API Settings",
            "OpenAlex APIキー・mailto・キャッシュ設定と接続テスト",
            "Manage API key, mailto, cache TTL, and test connection",
        ),
    ],
}


def main() -> None:
    ensure_data_dirs()
    init_db()
    apply_custom_theme()

    settings = load_settings()
    if "lang" not in st.session_state:
        st.session_state["lang"] = settings.language

    # Enforce ID + Password login when APP_LOGIN_ID / APP_LOGIN_PASSWORD or [auth_users] is configured
    logged_in_user = require_login(lang=st.session_state["lang"])

    with st.sidebar:
        st.markdown(f"### {t('app_title', lang=st.session_state['lang'])}")
        st.caption(t("app_subtitle", lang=st.session_state["lang"]))
        render_logout_sidebar_widget(logged_in_user, lang=st.session_state["lang"])

        lang_choice = st.radio(
            t("language_label", lang=st.session_state["lang"]),
            options=["ja", "en"],
            format_func=lambda x: "日本語" if x == "ja" else "English",
            index=0 if st.session_state["lang"] == "ja" else 1,
            horizontal=True,
        )
        if lang_choice != st.session_state["lang"]:
            st.session_state["lang"] = lang_choice
            settings.language = lang_choice
            save_settings(settings)
            st.rerun()

        lang = st.session_state["lang"]
        st.divider()

        section = st.selectbox(
            "カテゴリ / Section",
            options=list(MENU_STRUCTURE.keys()),
            index=0,
        )
        sec_ja, sec_en = SECTION_DESCRIPTIONS[section]
        st.caption(sec_ja if lang == "ja" else sec_en)

        sub_items = MENU_STRUCTURE[section]
        if len(sub_items) == 1:
            selected_page = sub_items[0][0]
        else:
            labels = [name for name, _, _ in sub_items]
            captions = [ja_sub if lang == "ja" else en_sub for _, ja_sub, en_sub in sub_items]
            selected_page = st.radio(
                "機能 / Feature",
                options=labels,
                captions=captions,
                index=0,
            )

        st.divider()
        st.caption("Data Source: OpenAlex REST API")

    repo = ResearchRepository()
    repo.seed_default_journals_if_empty()
    cache = SQLiteCache(default_ttl_hours=settings.cache_ttl_hours)
    client = OpenAlexClient(settings=settings, cache=cache)
    bib_analyzer = BibliometricAnalyzer()
    journal_analyzer = JournalAnalyzer()
    research_analyzer = ResearchIntelligenceAnalyzer()
    network_analyzer = NetworkAnalyzer()
    editorial_analyzer = EditorialIntelligenceAnalyzer()

    if selected_page == "Dashboard":
        render_dashboard(repo=repo, client=client, settings=settings, lang=lang)
    elif selected_page == "Journal Data Extractor":
        render_journal_extractor(client=client, repo=repo, settings=settings, lang=lang)
    elif selected_page == "Keyword & Boolean Search":
        render_keyword_extractor(client=client, repo=repo, settings=settings, lang=lang)
    elif selected_page == "Author Data Extractor":
        render_author_extractor(client=client, repo=repo, settings=settings, lang=lang)
    elif selected_page == "Journal Analysis":
        render_journal_analysis(analyzer=journal_analyzer, repo=repo, lang=lang, client=client)
    elif selected_page == "Journal Benchmarking":
        render_journal_benchmarking(analyzer=journal_analyzer, repo=repo, lang=lang, client=client)
    elif selected_page == "Journal Topic Positioning":
        render_journal_topic_positioning(analyzer=journal_analyzer, lang=lang)
    elif selected_page == "Citation Flow":
        render_citation_flow(analyzer=journal_analyzer, lang=lang, client=client)
    elif selected_page == "Hot Paper Finder":
        render_hot_paper_finder(analyzer=research_analyzer, lang=lang)
    elif selected_page == "Research Trend Detector":
        render_research_trend_detector(analyzer=research_analyzer, lang=lang)
    elif selected_page == "Emerging Research Topics":
        render_emerging_research_topics(analyzer=research_analyzer, lang=lang)
    elif selected_page == "Topic Analysis":
        render_topic_analysis(analyzer=research_analyzer, lang=lang)
    elif selected_page == "Author Analysis":
        render_author_analysis(analyzer=bib_analyzer, lang=lang)
    elif selected_page == "Institution Analysis":
        render_institution_analysis(analyzer=bib_analyzer, lang=lang)
    elif selected_page == "Country Analysis":
        render_country_analysis(analyzer=bib_analyzer, lang=lang)
    elif selected_page == "Citation Analysis":
        render_citation_analysis(analyzer=bib_analyzer, lang=lang)
    elif selected_page == "Co-authorship Network":
        render_coauthorship_network(analyzer=network_analyzer, lang=lang)
    elif selected_page == "Citation Network":
        render_citation_network(analyzer=network_analyzer, lang=lang)
    elif selected_page == "Research Gap Finder":
        render_research_gap_finder(analyzer=editorial_analyzer, journal_analyzer=journal_analyzer, lang=lang)
    elif selected_page == "Special Issue Planner":
        render_special_issue_planner(analyzer=editorial_analyzer, lang=lang)
    elif selected_page == "Author & Institution Discovery":
        render_author_institution_discovery(analyzer=editorial_analyzer, lang=lang)
    elif selected_page == "Research Alert":
        render_research_alert(analyzer=editorial_analyzer, client=client, repo=repo, lang=lang)
    elif selected_page == "Journal Strategy Report":
        render_journal_strategy_report(analyzer=editorial_analyzer, journal_analyzer=journal_analyzer, lang=lang)
    elif selected_page == "Data Acquisition":
        render_data_acquisition(client=client, repo=repo, settings=settings, lang=lang)
    elif selected_page == "Search History":
        render_search_history(repo=repo, lang=lang)
    elif selected_page == "Data Cache":
        render_data_cache(cache=cache, lang=lang)
    elif selected_page == "Export Center":
        render_export_center(repo=repo, lang=lang)
    elif selected_page == "API Settings":
        render_api_settings(settings=settings, lang=lang)
    else:
        render_planned_feature(selected_page, "", lang=lang)


if __name__ == "__main__":
    main()
