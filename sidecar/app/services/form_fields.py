"""AcroForm field extraction + field-name → entity-type classification.

Two layers:
  * Local (pypdf) — works offline, no creds. Covers any PDF with AcroForm
    fields filled in.
  * Adobe PDF Services "Export PDF Form Data" — optional, used when
    ``ADOBE_CLIENT_ID`` / ``ADOBE_CLIENT_SECRET`` are configured. This is the
    authoritative path for Adobe-enterprise demos because it's the same API
    Adobe Experience Cloud customers already use.

The caller passes the resulting :class:`FormField` list into the detector so
form-defined values become high-confidence detections, regardless of whether
Presidio's NER would have caught them in body text.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader


@dataclass(frozen=True)
class FormField:
    name: str
    value: str
    entity_type: str  # business-facing type matching _TYPE_MAP values
    source: str       # "acroform" | "adobe_export" | "xfa"


# Ordered list of (regex, entity_type) pairs for field-name classification.
# First match wins — order is significant. Rules are tightened to anchor on
# whole-word tokens (separated by `_`, `-`, or whitespace) so greedy ``.*``
# patterns can't eat cross-token context.
#
# Curated for claim / HR / policy / tax forms — the common Adobe enterprise
# use cases.
_TOK = r"(?:_|-|\s|^|(?=[A-Z]))"  # token boundary char class
_FIELD_NAME_RULES: list[tuple[re.Pattern[str], str]] = [
    # --- 1. highest-specificity IDs first ---
    (re.compile(r"(?i)(?:^|[_\-\s])(ssn|social[_\s-]*security)(?:$|[_\-\s])"), "ssn"),
    (re.compile(r"(?i)(?:^|[_\-\s])(tfn|tax[_\s-]*file[_\s-]*number)(?:$|[_\-\s])"), "ssn"),
    (re.compile(r"(?i)(?:^|[_\-\s])(abn|acn|ein|itin)(?:$|[_\-\s])"), "organization"),
    (re.compile(r"(?i)(?:^|[_\-\s])(passport|licen[cs]e|medicare|nhs)(?:$|[_\-\s])"), "identifier"),
    (re.compile(r"(?i)(?:^|[_\-\s])(dob|birthdate|date[_\s-]*of[_\s-]*birth)(?:$|[_\-\s])"), "date"),

    # --- 2. person-ish BEFORE claim/policy account rules ---
    # "claimant_name" must match person, not account, so this rule precedes
    # the `claim`/`policy` account rule below.
    (
        re.compile(
            r"(?i)(?:^|[_\-\s])"
            r"(first[_\s-]*name|last[_\s-]*name|given[_\s-]*name|surname|"
            r"family[_\s-]*name|full[_\s-]*name|middle[_\s-]*name|"
            r"claimant[_\s-]*name|applicant[_\s-]*name|insured[_\s-]*name|"
            r"employee[_\s-]*name|contact[_\s-]*name|name)"
            r"(?:$|[_\-\s])"
        ),
        "person",
    ),

    # --- 3. contact details ---
    (re.compile(r"(?i)(?:^|[_\-\s])(email|e[-\s]?mail)(?:$|[_\-\s])"), "email"),
    (re.compile(r"(?i)(?:^|[_\-\s])(phone|mobile|cell|telephone|fax)(?:$|[_\-\s])"), "phone"),
    (
        re.compile(
            r"(?i)(?:^|[_\-\s])(addr(?:ess)?|street|suburb|city|postcode|zip|state)(?:$|[_\-\s])"
        ),
        "address",
    ),

    # --- 4. financial / reference numbers ---
    (
        re.compile(
            r"(?i)(?:^|[_\-\s])"
            r"(account[_\s-]*(?:no|number|num|id)?|acct|iban|bsb|"
            r"policy[_\s-]*(?:no|number|num|id)|"
            r"claim[_\s-]*(?:no|number|num|id)|"
            r"reference[_\s-]*(?:no|number|num)|ref[_\s-]*(?:no|number|num)|"
            r"member[_\s-]*(?:no|number|id)|customer[_\s-]*(?:no|number|id))"
            r"(?:$|[_\-\s])"
        ),
        "account",
    ),

    # --- 5. organisation (lowest priority so specific IDs above win first) ---
    (
        re.compile(
            r"(?i)(?:^|[_\-\s])(company|organi[sz]ation|employer|business|firm)(?:$|[_\-\s])"
        ),
        "organization",
    ),

    # --- 6. generic "claimant/applicant/etc." used as a bare token ---
    (
        re.compile(
            r"(?i)(?:^|[_\-\s])(claimant|applicant|insured|employee|contact|beneficiary)(?:$|[_\-\s])"
        ),
        "person",
    ),
]
del _TOK  # kept for regex readability; not referenced directly


def classify_field_name(name: str) -> str | None:
    """Return an entity type for a field name, or ``None`` if no rule matches."""
    for pattern, entity_type in _FIELD_NAME_RULES:
        if pattern.search(name):
            return entity_type
    return None


def classify_field_value(value: str) -> str | None:
    """Classify a field by running its value through the detection pipeline.

    Used as a fallback when the field name is opaque (``f1_01[0]``-style XFA
    names that government forms often use). If the value contains recognisable
    PII — SSN, email, phone, credit card, ABN, TFN, etc. — we adopt its
    entity type.

    Import is local to avoid a circular dependency with ``detector`` which
    imports modules from this package at analyser-warm time.
    """
    if not value:
        return None
    from app.services.detector import detect

    dets = detect(value)
    if not dets:
        return None
    # Prefer a detection that covers the ENTIRE value — partial matches on
    # substrings tend to be noise.
    full_cover = [d for d in dets if d.end - d.start == len(value)]
    pool = full_cover or dets
    best = max(pool, key=lambda d: d.score)
    return best.entity_type


def classify(name: str, value: str) -> str | None:
    """Best-effort entity-type classification.

    Tries name-based rules first; falls back to value-based detection when
    the field name yields nothing.
    """
    return classify_field_name(name) or classify_field_value(value)


def extract_acroform_fields(pdf_bytes: bytes) -> list[FormField]:
    """Read AcroForm fields from a PDF using pypdf. No external services.

    Returns only fields with a non-empty value whose name we can classify.
    Fields we cannot classify are skipped (they're not useful as PII signals).

    Returns an empty list (never raises) for encrypted, malformed, or
    zero-byte inputs — the caller is never responsible for handling
    per-format PDF quirks.
    """
    if not pdf_bytes:
        return []
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        # Encrypted PDFs open successfully but every method call raises
        # FileNotDecryptedError. Skip gracefully — we have no password.
        if reader.is_encrypted:
            return []
        raw_fields = reader.get_fields() or {}
    except Exception:  # noqa: BLE001 — pypdf raises a zoo of exceptions
        return []
    fields: list[FormField] = []
    for name, field_obj in raw_fields.items():
        value = _field_value_to_str(field_obj.get("/V"))
        if not value:
            continue
        entity_type = classify(name, value)
        if not entity_type:
            continue
        fields.append(
            FormField(name=name, value=value, entity_type=entity_type, source="acroform")
        )
    return fields


def _field_value_to_str(raw: object) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        try:
            return raw.decode("utf-16") if raw.startswith(b"\xfe\xff") else raw.decode("utf-8", errors="ignore")
        except UnicodeDecodeError:
            return ""
    return str(raw).strip()
