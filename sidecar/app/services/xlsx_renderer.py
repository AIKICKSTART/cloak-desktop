"""Apply a substitution mapping to an XLSX workbook in-place.

For every text-valued cell, replace any matched substrings. Formula
cells (values that start with '=') are left alone because openpyxl
treats them as the formula source — replacing in-formula would break
the workbook.
"""

from __future__ import annotations

import io
import re

from openpyxl import load_workbook

_BOUNDARY_LABELS = {"SWAP", "RETAIN", "BLOCK"}
_GENERIC_FALSE_POSITIVES = {
    "address",
    "addresses",
    "account",
    "accounts",
    "contact",
    "contacts",
    "email",
    "medical declaration",
    "names",
    "passport",
    "product management",
    "phone",
}
_MONTH_HEADER_RE = re.compile(
    r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+aud$",
    re.IGNORECASE,
)
_CELL_REF_FRAGMENT_RE = re.compile(r"^[A-Za-z0-9 _-]+![A-Z]{1,3}\d+$")


def render(
    xlsx_bytes: bytes,
    mapping: dict[str, str],
    *,
    variant: str,
) -> bytes:
    if variant == "original" or not mapping:
        return xlsx_bytes

    wb = load_workbook(io.BytesIO(xlsx_bytes))
    items = sorted(mapping.items(), key=lambda kv: -len(kv[0]))

    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                value = cell.value
                if value is None:
                    continue
                if isinstance(value, str):
                    if value.startswith("="):
                        continue
                    new_value: str | int | float | bool = value
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    # Numeric identifiers are common in spreadsheets
                    # (account numbers, employee IDs, claim IDs). If the
                    # detector classified the displayed number as SWAP-policy
                    # PII, convert just that cell to the placeholder/synthetic
                    # string instead of leaking the raw numeric value.
                    new_value = str(value)
                else:
                    continue
                if _is_boundary_label(new_value):
                    continue
                for original, replacement in items:
                    new_value = _replace_value(str(new_value), original, replacement)
                if new_value != value:
                    cell.value = new_value

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _is_boundary_label(value: object) -> bool:
    return str(value).strip().upper() in _BOUNDARY_LABELS


def _replace_value(value: str, original: str, replacement: str) -> str:
    if not original or not replacement:
        return value
    original_text = str(original)
    trimmed = original_text.strip()
    if not trimmed:
        return value
    if trimmed.lower() in _GENERIC_FALSE_POSITIVES:
        return value
    if _MONTH_HEADER_RE.match(trimmed):
        return value
    if _CELL_REF_FRAGMENT_RE.match(trimmed):
        return value
    if trimmed.isalpha() and len(trimmed) <= 3:
        return value
    if trimmed.isalnum() and len(trimmed) <= 2:
        return value
    return re.sub(re.escape(original_text), lambda _match: replacement, value)
