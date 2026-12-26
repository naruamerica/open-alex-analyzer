"""Abstract base interface for academic data sources (OpenAlex, future PubMed/Crossref/Europe PMC)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


# Complete list of all 25 official OpenAlex Work.type values (verified against OpenAlex API)
OPENALEX_WORK_TYPES: list[str] = [
    "article",
    "review",
    "letter",
    "editorial",
    "preprint",
    "erratum",
    "retraction",
    "conference-paper",
    "conference-abstract",
    "book",
    "book-chapter",
    "book-review",
    "data-paper",
    "dissertation",
    "software-paper",
    "dataset",
    "report",
    "reference-entry",
    "peer-review",
    "paratext",
    "software",
    "standard",
    "study-registration",
    "supplementary-materials",
    "other",
]


def build_boolean_search_query(raw_input: str, operator: str = "AND") -> str:
    """
    Convert single or multiple keywords (newline/comma-separated) into an OpenAlex boolean query.
    If operator == 'RAW', return the user's expression verbatim.
    """
    text = raw_input.strip()
    if not text:
        return ""
    if operator.upper() == "RAW":
        return text

    # Split by newline or comma (both half-width and full-width)
    parts: list[str] = []
    for line in text.splitlines():
        for chunk in line.replace("、", ",").split(","):
            term = chunk.strip()
            if term:
                parts.append(term)
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]

    op = " OR " if operator.upper() == "OR" else " AND "
    formatted = [
        f'"{p}"' if (" " in p and not (p.startswith('"') and p.endswith('"'))) else p
        for p in parts
    ]
    return op.join(formatted)


@dataclass
class SearchQuery:
    """Unified search query parameters shared across acquisition and analysis pages."""

    keyword: str = ""
    year_start: Optional[int] = None
    year_end: Optional[int] = None
    author_id: str = ""
    institution_id: str = ""
    country_code: str = ""
    source_id: str = ""
    issn: str = ""
    topic_id: str = ""
    work_type: str = ""
    exclude_preprints: bool = False
    is_oa: Optional[bool] = None
    min_citations: Optional[int] = None
    sort: str = "cited_by_count:desc"
    max_records: int = 200
    per_page: int = 100

    def to_dict(self) -> dict[str, Any]:
        return {
            "keyword": self.keyword,
            "year_start": self.year_start,
            "year_end": self.year_end,
            "author_id": self.author_id,
            "institution_id": self.institution_id,
            "country_code": self.country_code,
            "source_id": self.source_id,
            "issn": self.issn,
            "topic_id": self.topic_id,
            "work_type": self.work_type,
            "exclude_preprints": self.exclude_preprints,
            "is_oa": self.is_oa,
            "min_citations": self.min_citations,
            "sort": self.sort,
            "max_records": self.max_records,
        }

    def label(self) -> str:
        parts = []
        if self.keyword:
            parts.append(f"kw:{self.keyword}")
        if self.source_id:
            parts.append(f"src:{self.source_id}")
        if self.issn:
            parts.append(f"issn:{self.issn}")
        if self.author_id:
            parts.append(f"auth:{self.author_id}")
        if self.institution_id:
            parts.append(f"inst:{self.institution_id}")
        if self.country_code:
            parts.append(f"country:{self.country_code}")
        if self.topic_id:
            parts.append(f"topic:{self.topic_id}")
        if self.year_start or self.year_end:
            parts.append(f"{self.year_start or ''}..{self.year_end or ''}")
        return " | ".join(parts) if parts else "All works"


@dataclass
class RateLimitInfo:
    credits_limit: Optional[int] = None
    credits_used: Optional[int] = None
    credits_remaining: Optional[int] = None
    resets_in_seconds: Optional[int] = None
    resets_at: Optional[str] = None
    last_request_credits: Optional[int] = None


@dataclass
class FetchResult:
    """Standardized result object distinguishing success, empty (0 hits), and error."""

    status: str  # "success" | "empty" | "error"
    data_source: str
    total_hits: int = 0
    fetched_count: int = 0
    works: list[dict[str, Any]] = field(default_factory=list)
    from_cache: bool = False
    http_status: Optional[int] = None
    credits_used: int = 0
    rate_limit: Optional[RateLimitInfo] = None
    error_message: Optional[str] = None


ProgressCallback = Callable[[int, int, int], None]


class BaseDataSource(ABC):
    """Abstract interface so future sources (PubMed, Crossref, Europe PMC) plug in cleanly."""

    source_name: str = "base"

    @abstractmethod
    def test_connection(self) -> dict[str, Any]:
        """Verify API connectivity and return status metadata."""

    @abstractmethod
    def search_works(
        self,
        query: SearchQuery,
        use_cache: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> FetchResult:
        """Fetch works matching query with pagination and explicit empty/error handling."""
