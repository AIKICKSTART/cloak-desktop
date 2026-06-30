"""Generate 5 Adobe AcroForm demo PDFs across enterprise scenarios.

Every field name is semantic (``claimant_name``, ``patient_ssn``,
``employee_dob``, …) so:

  * Our :func:`classify_field_name` maps each cleanly to an entity type.
  * Adobe's Export PDF Form Data API returns the exact name → value JSON.
  * The demo narrative works for insurance, healthcare, HR, banking, and
    legal enterprise customers — the five pillars of Adobe Acrobat's
    enterprise base.

All PII is synthetic. Nothing here references a real person, account, or
policy number. Run with:

    uv run python scripts/make_demo_fixtures.py
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from reportlab.lib.colors import black, lightgrey, white
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas as rl_canvas

OUT_DIR = Path(__file__).resolve().parent.parent.parent / "docs" / "fixtures" / "samples"


# reportlab's AcroForm encoder only handles a narrow byte range. Swap any
# non-ASCII punctuation (em-dash, curly quotes, ellipsis) for ASCII equivalents
# so the field streams render cleanly.
_ASCII_SWAPS = {
    "\u2014": "-",   # em dash
    "\u2013": "-",   # en dash
    "\u2018": "'",   # left single quote
    "\u2019": "'",   # right single quote
    "\u201c": '"',   # left double quote
    "\u201d": '"',   # right double quote
    "\u2026": "...", # ellipsis
    "\u00a0": " ",   # nbsp
}


def _ascii(s: str) -> str:
    for k, v in _ASCII_SWAPS.items():
        s = s.replace(k, v)
    return s.encode("ascii", "ignore").decode("ascii")


@dataclass
class Field:
    label: str
    name: str
    value: str
    multiline: bool = False
    height: int = 20


@dataclass
class Fixture:
    filename: str
    title: str
    subtitle: str
    fields: list[Field]


# ---------------------------------------------------------------------------
# 1. Motor vehicle insurance claim  (CONFIDENTIAL)
# ---------------------------------------------------------------------------

INSURANCE_CLAIM = Fixture(
    filename="demo-insurance-claim.pdf",
    title="Motor Vehicle Insurance Claim",
    subtitle="Personal Lines — Claim Intake Form",
    fields=[
        Field("Claimant name", "claimant_name", "Priya Chandrasekar"),
        Field("Email", "claimant_email", "priya.chandrasekar@northwindmutual.example"),
        Field("Mobile", "claimant_phone", "+61 412 998 071"),
        Field(
            "Residential address",
            "claimant_address",
            "Unit 9, 221B Wattle Grove Avenue, Parramatta NSW 2150",
        ),
        Field("Date of birth (yyyy-mm-dd)", "claimant_dob", "1986-07-14"),
        Field("Policy number", "policy_number", "POL-NWM-4471-22X"),
        Field("Claim reference", "claim_reference", "CLM-AU-00218-2026"),
        Field("Bank account number", "account_number", "9887-4412-7702-6631"),
        Field("BSB", "account_bsb", "062-115"),
        Field("Driver licence", "drivers_license", "NSW 27 415 884"),
        Field(
            "Incident description",
            "claim_description",
            (
                "Insured vehicle rear-ended while stationary at the intersection "
                "of George Street and Market Street on 2026-04-11. Front-right "
                "quarter panel and passenger headlight require replacement. "
                "Third-party admitted fault at scene; police report filed."
            ),
            multiline=True,
            height=66,
        ),
    ],
)

# ---------------------------------------------------------------------------
# 2. Patient intake form  (CONFIDENTIAL — health_id bumps severity)
# ---------------------------------------------------------------------------

PATIENT_INTAKE = Fixture(
    filename="demo-patient-intake.pdf",
    title="Patient Intake & Consent",
    subtitle="New Patient Registration — Allied Health",
    fields=[
        Field("Patient name", "patient_name", "Marcus Okonjo-Turner"),
        Field("Email", "patient_email", "marcus.okonjo@silverwoodclinics.example"),
        Field("Mobile", "patient_phone", "+44 7700 900 471"),
        Field(
            "Residential address",
            "patient_address",
            "Flat 4B, 88 Ashworth Terrace, Islington, London N1 2QE",
        ),
        Field("Date of birth", "patient_dob", "1979-03-02"),
        Field("NHS number", "patient_nhs", "485 777 3456"),
        Field(
            "Emergency contact name", "emergency_contact_name", "Rosalind Okonjo-Turner"
        ),
        Field("Emergency contact phone", "emergency_contact_phone", "+44 7700 900 113"),
        Field("Medicare card number", "medicare_number", "2953 88470 2-7"),
        Field("Presenting complaint", "presenting_complaint",
              "Lower back pain, 6 weeks, worse with prolonged sitting. "
              "No radicular symptoms. Currently taking paracetamol 1g TDS.",
              multiline=True, height=54),
        Field("Known allergies", "allergies", "Penicillin (anaphylaxis, 2011); latex (mild contact)."),
    ],
)

# ---------------------------------------------------------------------------
# 3. HR new-hire onboarding  (CONFIDENTIAL — tax_id bumps severity)
# ---------------------------------------------------------------------------

HR_ONBOARDING = Fixture(
    filename="demo-hr-onboarding.pdf",
    title="New Employee Onboarding",
    subtitle="HR Commencement Pack — Tax & Payroll Details",
    fields=[
        Field("Employee full name", "employee_name", "Harper Stangelund"),
        Field("Preferred name", "employee_preferred_name", "Harper"),
        Field("Work email", "employee_email", "harper.stangelund@lumenbrook.example"),
        Field("Personal mobile", "employee_phone", "+61 455 102 998"),
        Field(
            "Residential address",
            "employee_address",
            "Unit 17, 55 Cascade Parade, South Yarra VIC 3141",
        ),
        Field("Date of birth", "employee_dob", "1994-11-28"),
        Field("Tax file number", "employee_tfn", "876 331 452"),
        Field("Superannuation member number", "employee_super_member", "MBR-AUSUP-77104298"),
        Field("Bank account number", "employee_account", "041 392 7706"),
        Field("Bank BSB", "employee_bsb", "083-004"),
        Field("Emergency contact name", "emergency_contact_name", "Ingrid Stangelund"),
        Field("Emergency contact phone", "emergency_contact_phone", "+61 400 771 221"),
    ],
)

# ---------------------------------------------------------------------------
# 4. Loan / credit application  (CONFIDENTIAL)
# ---------------------------------------------------------------------------

LOAN_APPLICATION = Fixture(
    filename="demo-loan-application.pdf",
    title="Personal Loan Application",
    subtitle="Unsecured Credit — Individual Applicant",
    fields=[
        Field("Applicant name", "applicant_name", "Diego Arroyo-Fernandez"),
        Field("Email", "applicant_email", "diego.arroyo@coalbrookfinance.example"),
        Field("Mobile", "applicant_phone", "(415) 555 0271"),
        Field(
            "Residential address",
            "applicant_address",
            "2418 Clement Street, San Francisco, CA 94121",
        ),
        Field("Date of birth", "applicant_dob", "1988-09-19"),
        Field("Social Security Number", "applicant_ssn", "431-87-9240"),
        Field("Employer EIN", "employer_ein", "82-4418776"),
        Field("Annual income (USD)", "applicant_income", "142,500"),
        Field("Existing bank account", "applicant_account", "5284-6610-9983-1117"),
        Field("Requested loan amount (USD)", "loan_amount_requested", "38,000"),
        Field("Loan purpose", "loan_purpose", "Home renovation — primary residence kitchen refit."),
    ],
)

# ---------------------------------------------------------------------------
# 5. Legal engagement / retainer  (RESTRICTED — document label triggers it)
# ---------------------------------------------------------------------------

LEGAL_RETAINER = Fixture(
    filename="demo-legal-retainer.pdf",
    title="Legal Engagement Letter",
    subtitle="CABINET IN CONFIDENCE · Retainer and Cost Disclosure",
    fields=[
        Field("Client name", "client_name", "Aisha bint Rashid al-Qasimi"),
        Field("Email", "client_email", "aisha.alqasimi@granvilletower.example"),
        Field("Mobile", "client_phone", "+61 433 229 017"),
        Field(
            "Residential address",
            "client_address",
            "Level 18, 1 Bligh Street, Sydney NSW 2000",
        ),
        Field("Date of birth", "client_dob", "1972-01-22"),
        Field("Passport number", "client_passport", "PA4418226"),
        Field("Matter reference", "matter_reference", "MTR-GRAN-2026-0047"),
        Field(
            "Counterparty",
            "matter_counterparty",
            "Northshore Holdings Pty Ltd (ACN 612 847 009)",
        ),
        Field("Retainer bank account", "retainer_account", "0142-7706-3318-9044"),
        Field("Retainer BSB", "retainer_bsb", "062-000"),
        Field(
            "Engagement scope",
            "engagement_scope",
            (
                "Advice and representation in relation to a contractual dispute "
                "concerning a share purchase agreement dated 2024-08-12. Scope "
                "includes pleadings, mediation, and — if required — hearing to "
                "judgment in the NSW Supreme Court, Equity Division."
            ),
            multiline=True,
            height=84,
        ),
    ],
)

FIXTURES: list[Fixture] = [
    INSURANCE_CLAIM,
    PATIENT_INTAKE,
    HR_ONBOARDING,
    LOAN_APPLICATION,
    LEGAL_RETAINER,
]


def _make_form(fixture: Fixture, field_fn: Callable[..., None]) -> None:
    """Render the form fields in a consistent layout."""
    y = 670
    for f in fixture.fields:
        field_fn(fixture, f, y)
        y -= 48 + (f.height - 20 if f.multiline else 0)


def build_fixture(fixture: Fixture) -> None:
    out = OUT_DIR / fixture.filename
    pdf = rl_canvas.Canvas(str(out), pagesize=letter)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(72, 730, _ascii(fixture.title))
    pdf.setFont("Helvetica-Oblique", 10)
    pdf.setFillColor(lightgrey)
    pdf.drawString(72, 714, _ascii(fixture.subtitle))
    pdf.setFillColor(black)

    form = pdf.acroForm

    def render(fx: Fixture, f: Field, y: int) -> None:
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(72, y, _ascii(f.label))
        form.textfield(
            name=f.name,
            value=_ascii(f.value),
            x=72,
            y=y - f.height - 2,
            width=456,
            height=f.height,
            borderStyle="inset",
            borderColor=black,
            fillColor=white,
            textColor=black,
            forceBorder=True,
            fontName="Helvetica",
            fontSize=10,
            fieldFlags="multiline" if f.multiline else "",
        )

    _make_form(fixture, render)

    pdf.setFont("Helvetica-Oblique", 8)
    pdf.setFillColor(lightgrey)
    pdf.drawString(
        72,
        42,
        "Synthetic data — generated by make_demo_fixtures.py. Do not treat as real PII.",
    )

    pdf.showPage()
    pdf.save()
    print(f"  {fixture.filename:36s} ({out.stat().st_size:,} bytes)")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Writing demo fixtures to {OUT_DIR}")
    for fx in FIXTURES:
        build_fixture(fx)
    print("Done.")


if __name__ == "__main__":
    main()
