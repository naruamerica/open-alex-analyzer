"""CSV and Excel (Openpyxl) export helpers with control-character sanitization."""

from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd

# Openpyxl rejects ASCII control chars 0x00-0x08, 0x0B, 0x0C, 0x0E-0x1F
_ILLEGAL_XLSX_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _sanitize_excel_value(val: Any) -> Any:
    if isinstance(val, str):
        cleaned = _ILLEGAL_XLSX_RE.sub("", val)
        if len(cleaned) > 32000:
            cleaned = cleaned[:32000] + "..."
        return cleaned
    return val


def records_to_csv_bytes(records: list[dict[str, Any]]) -> bytes:
    """Serialize records to UTF-8 with BOM CSV bytes (Excel-friendly for Japanese text)."""
    df = pd.DataFrame(records)
    return df.to_csv(index=False).encode("utf-8-sig")


def records_to_excel_bytes(
    sheets: dict[str, list[dict[str, Any]]],
) -> bytes:
    """Serialize one or more named sheets into an .xlsx byte buffer using Openpyxl."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for sheet_name, rows in sheets.items():
            safe_name = sheet_name[:31] or "Data"
            sanitized_rows = [
                {k: _sanitize_excel_value(v) for k, v in row.items()}
                for row in rows
            ]
            df = pd.DataFrame(sanitized_rows)
            df.to_excel(writer, sheet_name=safe_name, index=False)
            ws = writer.sheets[safe_name]
            for col_cells in ws.columns:
                max_len = 0
                col_letter = col_cells[0].column_letter
                for cell in col_cells[:100]:
                    val = str(cell.value) if cell.value is not None else ""
                    max_len = max(max_len, min(len(val), 50))
                ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 45)
    buf.seek(0)
    return buf.getvalue()
