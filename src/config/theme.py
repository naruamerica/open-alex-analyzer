"""UI theme and styling constants (White base + Navy/Blue academic palette)."""

from __future__ import annotations

import streamlit as st

NAVY_PRIMARY = "#1B365D"
BLUE_ACCENT = "#2B6CB0"
BLUE_LIGHT = "#EBF4FF"
SLATE_TEXT = "#1E293B"
MUTED_TEXT = "#64748B"
BORDER_COLOR = "#E2E8F0"
BG_WHITE = "#FFFFFF"
BG_SUBTLE = "#F8FAFC"

PLOTLY_COLORS = [
    "#1B365D",
    "#2B6CB0",
    "#3B82F6",
    "#0EA5E9",
    "#0D9488",
    "#6366F1",
    "#64748B",
]


def apply_custom_theme() -> None:
    """Inject clean academic white & navy CSS styling into Streamlit."""
    st.markdown(
        f"""
        <style>
            .stApp {{
                background-color: {BG_WHITE};
                color: {SLATE_TEXT};
            }}
            section[data-testid="stSidebar"] {{
                background-color: {BG_SUBTLE};
                border-right: 1px solid {BORDER_COLOR};
            }}
            h1, h2, h3 {{
                color: {NAVY_PRIMARY};
                font-weight: 600;
            }}
            .rip-header {{
                border-bottom: 2px solid {NAVY_PRIMARY};
                padding-bottom: 0.5rem;
                margin-bottom: 1.25rem;
            }}
            .rip-subtitle {{
                color: {MUTED_TEXT};
                font-size: 0.92rem;
                margin-top: -0.35rem;
            }}
            .rip-kpi-card {{
                background-color: {BG_WHITE};
                border: 1px solid {BORDER_COLOR};
                border-top: 3px solid {NAVY_PRIMARY};
                border-radius: 6px;
                padding: 0.9rem 1rem;
                box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            }}
            .rip-kpi-label {{
                color: {MUTED_TEXT};
                font-size: 0.8rem;
                font-weight: 500;
                margin-bottom: 0.25rem;
            }}
            .rip-kpi-value {{
                color: {NAVY_PRIMARY};
                font-size: 1.55rem;
                font-weight: 700;
                line-height: 1.2;
            }}
            .rip-kpi-sub {{
                color: {MUTED_TEXT};
                font-size: 0.75rem;
                margin-top: 0.25rem;
            }}
            .rip-badge-phase {{
                display: inline-block;
                background-color: {BLUE_LIGHT};
                color: {NAVY_PRIMARY};
                border: 1px solid #BFDBFE;
                border-radius: 999px;
                padding: 0.15rem 0.65rem;
                font-size: 0.78rem;
                font-weight: 600;
            }}
            .rip-meta-bar {{
                background-color: {BG_SUBTLE};
                border: 1px solid {BORDER_COLOR};
                border-radius: 6px;
                padding: 0.6rem 0.9rem;
                font-size: 0.85rem;
                color: {SLATE_TEXT};
                margin-bottom: 1rem;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )
