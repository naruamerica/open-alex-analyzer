"""Shared SQL filter builder for consistent filtering across all local analysis pages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class LocalFilter:
    """Unified filter criteria applied to the local SQLite dataset."""

    keyword: str = ""
    year_start: Optional[int] = None
    year_end: Optional[int] = None
    work_type: str = ""
    oa_only: bool = False
    min_citations: int = 0
    country_code: str = ""
    source_id: str = ""
    source_ids: tuple[str, ...] = ()
    registered_only: bool = False
    topic_name: str = ""

    def describe(self, lang: str = "ja") -> str:
        parts: list[str] = []
        if self.keyword.strip():
            parts.append(f"Keyword='{self.keyword.strip()}'")
        if self.year_start is not None or self.year_end is not None:
            parts.append(f"Year={self.year_start or 'Any'}–{self.year_end or 'Any'}")
        if self.work_type:
            parts.append(f"Type={self.work_type}")
        if self.oa_only:
            parts.append("OA=Only")
        if self.min_citations > 0:
            parts.append(f"Citations>={self.min_citations}")
        if self.country_code.strip():
            parts.append(f"Country={self.country_code.strip().upper()}")
        if self.registered_only:
            parts.append("Journals=Registered Only" if lang == "en" else "ジャーナル=登録誌のみ")
        if self.source_ids:
            parts.append(f"Journals={len(self.source_ids)} selected")
        elif self.source_id.strip():
            parts.append(f"Source={self.source_id.strip()}")
        if self.topic_name.strip():
            parts.append(f"Topic={self.topic_name.strip()}")
        if not parts:
            return "全取得データ（フィルタなし）" if lang == "ja" else "All acquired works (no filters)"
        return " | ".join(parts)

    def to_sql_where(self, alias: str = "w") -> tuple[str, list[Any]]:
        clauses = ["1=1"]
        params: list[Any] = []

        if self.keyword.strip():
            like = f"%{self.keyword.strip()}%"
            clauses.append(f"({alias}.title LIKE ? OR {alias}.abstract_text LIKE ?)")
            params.extend([like, like])
        if self.year_start is not None:
            clauses.append(f"{alias}.publication_year >= ?")
            params.append(int(self.year_start))
        if self.year_end is not None:
            clauses.append(f"{alias}.publication_year <= ?")
            params.append(int(self.year_end))
        if self.work_type.strip():
            clauses.append(f"{alias}.type = ?")
            params.append(self.work_type.strip())
        if self.oa_only:
            clauses.append(f"{alias}.is_oa = 1")
        if self.min_citations and self.min_citations > 0:
            clauses.append(f"{alias}.cited_by_count >= ?")
            params.append(int(self.min_citations))
        if self.registered_only:
            clauses.append(
                f"{alias}.primary_source_id IN (SELECT source_id FROM journal_registry)"
            )
        if self.source_ids:
            ph = ",".join("?" for _ in self.source_ids)
            clauses.append(f"{alias}.primary_source_id IN ({ph})")
            params.extend(list(self.source_ids))
        elif self.source_id.strip():
            clauses.append(f"{alias}.primary_source_id = ?")
            params.append(self.source_id.strip())
        if self.country_code.strip():
            clauses.append(
                f"EXISTS (SELECT 1 FROM work_institutions wi_f "
                f"WHERE wi_f.work_id = {alias}.id AND wi_f.country_code = ?)"
            )
            params.append(self.country_code.strip().upper())
        if self.topic_name.strip():
            clauses.append(
                f"EXISTS (SELECT 1 FROM work_topics wt_f JOIN topics t_f ON wt_f.topic_id = t_f.id "
                f"WHERE wt_f.work_id = {alias}.id AND t_f.display_name LIKE ?)"
            )
            params.append(f"%{self.topic_name.strip()}%")

        return " AND ".join(clauses), params
