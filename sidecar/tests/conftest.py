"""Shared pytest fixtures — including the canonical demo PDF with known PII."""

from __future__ import annotations

import io
from dataclasses import dataclass

import pytest
from docx import Document
from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas as rl_canvas


@pytest.fixture(autouse=True)
def _test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """L2.5 GLiNER triggers a ~250MB model download on first call; disable
    globally in tests for speed + determinism. Pre-poison the pi-proxy health
    cache so tests don't make a real HTTP probe to localhost:4141 on every
    call to ``pi_available``.
    """
    from app.config import settings
    monkeypatch.setattr(settings, "enable_gliner_detector", False)
    from app.services import pi_chat as _pi_chat
    _pi_chat._PI_PROBE_CACHE[settings.pi_proxy_url] = False
    # /api/models probes the `codex`/`claude` CLIs via real subprocesses (up
    # to ~12s each); stub the availability check so tests never shell out.
    from app.routes import models as _models_route
    monkeypatch.setattr(_models_route, "cli_available", lambda provider: False)


@dataclass(frozen=True)
class PiiFixture:
    """PII values known to be in the generated claim-form PDF.

    Any test asserting the trust boundary uses these exact strings to verify
    they never reach a mock LLM payload.
    """

    person: str = "John Smith"
    address: str = "14 Smith Street, Sydney NSW 2000"
    account: str = "1234-5678-9012-3456"
    email: str = "john.smith@example.com"
    phone: str = "+61 412 345 678"

    def all_values(self) -> list[str]:
        return [self.person, self.address, self.account, self.email, self.phone]


@pytest.fixture
def pii() -> PiiFixture:
    return PiiFixture()


@pytest.fixture
def claim_form_pdf(pii: PiiFixture) -> bytes:
    """A small single-page PDF with known PII used across tests.

    Structure:
      - Heading
      - Claimant paragraph (mentions PERSON + ADDRESS twice to test AC-5 stable mapping)
      - Contact paragraph (EMAIL + PHONE)
      - Policy paragraph (ACCOUNT, PERSON again)
    """
    buf = io.BytesIO()
    pdf = rl_canvas.Canvas(buf, pagesize=letter)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(72, 720, "Claim Form - Motor Vehicle Incident")

    pdf.setFont("Helvetica", 11)
    y = 680
    lines = [
        "",
        f"Claimant: {pii.person}",
        f"Residential address: {pii.address}.",
        f"This claim is lodged by {pii.person} in respect of damage sustained at {pii.address}.",
        "",
        "Contact details:",
        f"Email: {pii.email}",
        f"Phone: {pii.phone}",
        "",
        "Policy and payment:",
        f"Linked account number: {pii.account}.",
        f"Please correspond with {pii.person} regarding settlement of this matter.",
    ]
    for line in lines:
        pdf.drawString(72, y, line)
        y -= 18

    pdf.showPage()
    pdf.save()
    return buf.getvalue()


@pytest.fixture
def claim_form_docx(pii: PiiFixture) -> bytes:
    """A small DOCX containing the same PII as ``claim_form_pdf``.

    Used by the DOCX pipeline tests to verify extract → replace →
    render round-trips remove every original.
    """
    doc = Document()
    doc.add_heading("Claim Form - Motor Vehicle Incident", level=1)
    doc.add_paragraph(f"Claimant: {pii.person}")
    doc.add_paragraph(f"Residential address: {pii.address}.")
    doc.add_paragraph(
        f"This claim is lodged by {pii.person} in respect of damage "
        f"sustained at {pii.address}."
    )
    doc.add_heading("Contact details", level=2)
    doc.add_paragraph(f"Email: {pii.email}")
    doc.add_paragraph(f"Phone: {pii.phone}")
    doc.add_heading("Policy and payment", level=2)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Account"
    table.cell(0, 1).text = pii.account
    table.cell(1, 0).text = "Contact"
    table.cell(1, 1).text = pii.person
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture
def claim_form_xlsx(pii: PiiFixture) -> bytes:
    """A small XLSX with the same PII spread across two sheets."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Claimants"
    ws["A1"] = "Name"
    ws["B1"] = "Address"
    ws["C1"] = "Account"
    ws["A2"] = pii.person
    ws["B2"] = pii.address
    ws["C2"] = pii.account
    contacts = wb.create_sheet("Contacts")
    contacts["A1"] = "Email"
    contacts["B1"] = "Phone"
    contacts["A2"] = pii.email
    contacts["B2"] = pii.phone
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
