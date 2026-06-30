"""Fill the official IRS W-9 PDF with test PII so the demo has a real,
recognisable fillable form with actual data.

W-9 field names are opaque (``topmostSubform[0].Page1[0].f1_01[0]``) — we
locate each field by its coordinates. Index reference:
  f1_01 = Name (line 1)
  f1_02 = Business name / disregarded entity (line 2)
  f1_07 = Address (line 5)
  f1_08 = City, state, ZIP (line 6)
  f1_11 = SSN
(if IRS renumbers fields we'll see it in the pypdf ``get_fields()`` output.)

Run: ``uv run python scripts/fill_w9_for_demo.py``
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader, PdfWriter

SRC = Path(__file__).resolve().parent.parent.parent / "docs" / "fixtures" / "samples" / "us-irs-w9.pdf"
OUT = Path(__file__).resolve().parent.parent.parent / "docs" / "fixtures" / "samples" / "us-irs-w9-filled.pdf"

VALUES = {
    "topmostSubform[0].Page1[0].f1_01[0]": "John Smith",
    "topmostSubform[0].Page1[0].f1_02[0]": "Smith Consulting LLC",
    "topmostSubform[0].Page1[0].f1_07[0]": "14 Smith Street",
    "topmostSubform[0].Page1[0].f1_08[0]": "Sydney, NSW 2000",
    "topmostSubform[0].Page1[0].f1_11[0]": "123-45-6789",
}


def main() -> None:
    reader = PdfReader(str(SRC))
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, VALUES)
    writer.write(str(OUT))
    print(f"Wrote {OUT.name} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
