"""Journal Strategy Report PDF (ReportLab) and multi-sheet Excel (Openpyxl) generator."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.export.tabular import records_to_excel_bytes

NAVY = colors.HexColor("#1B365D")
BLUE_LIGHT = colors.HexColor("#EBF4FF")
SLATE = colors.HexColor("#1E293B")
BORDER = colors.HexColor("#CBD5E1")


def _register_unicode_font() -> str:
    """Register a Japanese/Unicode TTF/TTC font on Windows or Linux (Streamlit Cloud); fall back to Helvetica."""
    candidates = [
        ("Meiryo", Path(r"C:\Windows\Fonts\meiryo.ttc"), 0),
        ("YuGothic", Path(r"C:\Windows\Fonts\YuGothR.ttc"), 0),
        ("MSGothic", Path(r"C:\Windows\Fonts\msgothic.ttc"), 0),
        ("NotoSansCJK", Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 0),
        ("NotoSansCJKJP", Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"), 0),
    ]
    for name, path, subfont_idx in candidates:
        if path.exists():
            try:
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, str(path), subfontIndex=subfont_idx))
                return name
            except Exception:
                continue
    return "Helvetica"


def _df_to_pdf_table(df: pd.DataFrame, max_rows: int, font_name: str) -> Table:
    sub = df.head(max_rows).fillna("")
    headers = [str(c) for c in sub.columns]
    data = [headers]
    for _, row in sub.iterrows():
        data.append([str(v)[:60] for v in row.tolist()])

    col_count = max(1, len(headers))
    avail_w = 180 * mm
    col_widths = [avail_w / col_count] * col_count

    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BLUE_LIGHT]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return tbl


def build_journal_strategy_pdf(bundle: dict[str, Any]) -> bytes:
    """Generate a structured 9-section Journal Strategy Report PDF using ReportLab."""
    font_name = _register_unicode_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title="Journal Strategy Report",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RIPTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=16,
        textColor=NAVY,
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "RIPH2",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=11,
        textColor=NAVY,
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "RIPBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=8.5,
        textColor=SLATE,
        leading=12,
    )

    ja = bundle.get("journal_analysis") or {}
    src = ja.get("source") or {}
    journal_name = src.get("display_name") or "Target Journal"

    story: list[Any] = [
        Paragraph(f"Journal Strategy Report: {journal_name}", title_style),
        Paragraph(
            f"OpenAlex Source ID: {src.get('id', 'N/A')} | ISSN-L: {src.get('issn_l') or 'N/A'} | "
            f"Period: {bundle.get('period', 'All')} | Generated: {bundle.get('generated_at', '')}",
            body_style,
        ),
        Spacer(1, 6),
    ]

    # 1 & 2. Publication & Citation Performance
    story.append(Paragraph("1-2. Publication & Citation Performance (Observed Data)", h2_style))
    kpi_df = pd.DataFrame(
        [
            {
                "Works": ja.get("works_count", 0),
                "Total Citations": ja.get("total_citations", 0),
                "Mean Citations": ja.get("avg_citations", 0),
                "Median Citations": ja.get("median_citations", 0),
                "Avg OpenAlex FWCI": ja.get("avg_fwci", "N/A"),
                "OA Rate (%)": ja.get("oa_rate", 0),
                "Intl Collab (%)": ja.get("intl_collab_rate", 0),
            }
        ]
    )
    story.append(_df_to_pdf_table(kpi_df, 5, font_name))

    # 3. Research Topic Composition
    story.append(Paragraph("3. Research Topic Composition (Top Primary Topics)", h2_style))
    topics_df = ja.get("topics", pd.DataFrame())
    if not topics_df.empty:
        story.append(_df_to_pdf_table(topics_df[["topic_name", "field_name", "works_count"]], 10, font_name))
    else:
        story.append(Paragraph("No topic metadata available.", body_style))

    # 4 & 5. Country, Institution & International Collaboration
    story.append(Paragraph("4-5. Top Contributing Countries & Institutions", h2_style))
    countries_df = ja.get("countries", pd.DataFrame())
    if not countries_df.empty:
        story.append(_df_to_pdf_table(countries_df, 10, font_name))
    insts_df = ja.get("institutions", pd.DataFrame())
    if not insts_df.empty:
        story.append(Spacer(1, 4))
        story.append(_df_to_pdf_table(insts_df[["institution_name", "country_code", "works_count"]], 10, font_name))

    # 6. Competitor Benchmarking
    story.append(Paragraph("6. Competitor Journal Benchmarking", h2_style))
    bench_df = (bundle.get("benchmark") or {}).get("summary", pd.DataFrame())
    if not bench_df.empty:
        cols = [
            c
            for c in [
                "journal_name", "works_count", "avg_citations",
                "avg_openalex_fwci", "top_10_pct_rate", "oa_rate", "intl_collab_rate",
            ]
            if c in bench_df.columns
        ]
        story.append(_df_to_pdf_table(bench_df[cols], 10, font_name))
    else:
        story.append(Paragraph("No competitor benchmark data available.", body_style))

    # 7. Hot Papers
    story.append(Paragraph("7. Top Cited & Hot Papers in Target Journal", h2_style))
    hot_df = (bundle.get("hot_papers") or {}).get("all_time", pd.DataFrame())
    if not hot_df.empty:
        cols = [c for c in ["title", "publication_year", "cited_by_count", "fwci", "oa_status"] if c in hot_df.columns]
        story.append(_df_to_pdf_table(hot_df[cols], 10, font_name))
    else:
        story.append(Paragraph("No hot papers available.", body_style))

    # 8. Emerging Research Topics
    story.append(Paragraph("8. Emerging Research Topics (Dataset-Wide)", h2_style))
    em_df = (bundle.get("emerging") or {}).get("topics", pd.DataFrame())
    if not em_df.empty:
        cols = [c for c in ["topic_name", "total_works", "work_growth_rate", "emerging_score"] if c in em_df.columns]
        story.append(_df_to_pdf_table(em_df[cols], 10, font_name))
    else:
        story.append(Paragraph("Insufficient multi-year data for emerging topic scoring.", body_style))

    # 9. Editorial Planning Considerations (System Suggestions clearly distinguished)
    story.append(Paragraph("9. Editorial Strategy Considerations (System Suggestions Based on Gaps)", h2_style))
    sugg_df = (bundle.get("gaps") or {}).get("suggestions_df", pd.DataFrame())
    if not sugg_df.empty:
        cols = [
            c
            for c in ["topic_name", "suggested_priority", "target_journal_works", "competitor_works"]
            if c in sugg_df.columns
        ]
        story.append(_df_to_pdf_table(sugg_df[cols], 10, font_name))
    else:
        story.append(
            Paragraph(
                "No major uncovered gaps detected against current competitor dataset. "
                "Acquire broader field/competitor works for deeper gap analysis.",
                body_style,
            )
        )

    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def build_journal_strategy_excel(bundle: dict[str, Any]) -> bytes:
    """Generate a multi-sheet Excel Journal Strategy Report using Openpyxl."""
    ja = bundle.get("journal_analysis") or {}
    sheets: dict[str, list[dict[str, Any]]] = {
        "1_Overview": [
            {
                "journal_name": (ja.get("source") or {}).get("display_name"),
                "source_id": (ja.get("source") or {}).get("id"),
                "period": bundle.get("period"),
                "generated_at": bundle.get("generated_at"),
                "works_count": ja.get("works_count", 0),
                "total_citations": ja.get("total_citations", 0),
                "avg_citations": ja.get("avg_citations", 0),
                "median_citations": ja.get("median_citations", 0),
                "avg_openalex_fwci": ja.get("avg_fwci"),
                "oa_rate_pct": ja.get("oa_rate", 0),
                "intl_collab_rate_pct": ja.get("intl_collab_rate", 0),
            }
        ],
        "2_Yearly": ja.get("yearly", pd.DataFrame()).to_dict(orient="records"),
        "3_Topics": ja.get("topics", pd.DataFrame()).to_dict(orient="records"),
        "4_Countries": ja.get("countries", pd.DataFrame()).to_dict(orient="records"),
        "5_Institutions": ja.get("institutions", pd.DataFrame()).to_dict(orient="records"),
        "6_Benchmark": (bundle.get("benchmark") or {}).get("summary", pd.DataFrame()).to_dict(orient="records"),
        "7_HotPapers": (bundle.get("hot_papers") or {}).get("all_time", pd.DataFrame()).head(50).to_dict(orient="records"),
        "8_EmergingTopics": (bundle.get("emerging") or {}).get("topics", pd.DataFrame()).head(50).to_dict(orient="records"),
        "9_GapSuggestions": (bundle.get("gaps") or {}).get("suggestions_df", pd.DataFrame()).to_dict(orient="records"),
    }
    return records_to_excel_bytes(sheets)
