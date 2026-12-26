"""Core bibliometric metrics (h-index, Full/Fractional counting, custom field-normalized index)."""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd


def compute_h_index(citations: Iterable[int | float | None]) -> int:
    """Compute h-index from a sequence of citation counts."""
    clean = sorted(
        (int(c) for c in citations if c is not None and c >= 0),
        reverse=True,
    )
    h = 0
    for rank, cites in enumerate(clean, start=1):
        if cites >= rank:
            h = rank
        else:
            break
    return h


def compute_dataset_relative_citation_index(df: pd.DataFrame) -> pd.Series:
    """
    Compute a custom dataset-internal Field- & Year-normalized Citation Index.

    Defined as: cited_by_count / mean(cited_by_count) within the same
    (field_name, publication_year, type) cohort in the currently filtered dataset.
    Clearly distinct from OpenAlex's global `fwci` field.
    Returns NaN when cohort mean is 0 or cohort metadata is missing.
    """
    if df.empty:
        return pd.Series(dtype=float)

    tmp = df[["cited_by_count", "field_name", "publication_year", "type"]].copy()
    tmp["field_key"] = tmp["field_name"].fillna("Unknown")
    tmp["type_key"] = tmp["type"].fillna("unknown")
    cohort_mean = tmp.groupby(["field_key", "publication_year", "type_key"])[
        "cited_by_count"
    ].transform("mean")
    result = np.where(
        (cohort_mean > 0) & tmp["publication_year"].notna(),
        tmp["cited_by_count"] / cohort_mean,
        np.nan,
    )
    return pd.Series(result, index=df.index, dtype=float)


def counting_mode_explanation(mode: str, lang: str = "ja") -> str:
    """Human-readable explanation of Full vs. Fractional Counting."""
    if mode == "fractional":
        return (
            "**Fractional Counting（按分カウント）**: 1論文に $N$ 個の国／機関が関与している場合、"
            "各エンティティに $1/N$ 件（被引用数も $1/N$）を配分します。国際共著が多い論文の二重計上を抑えます。"
            if lang == "ja"
            else "**Fractional Counting**: When $N$ unique countries/institutions co-author a work, "
            "each receives $1/N$ credit for works and citations, avoiding double counting."
        )
    return (
        "**Full Counting（全数カウント）**: 1論文にその国／機関が1名以上の著者として含まれていれば、"
        "各エンティティに `1.0` 件（および論文の総被引用数）を計上します。"
        if lang == "ja"
        else "**Full Counting**: Each participating country/institution receives `1.0` full work credit "
        "and full citation count per paper."
    )
