"""PII detection on extracted text. Wraps Presidio with a custom AU address recognizer.

Only this module knows about Presidio internals. Returns a flat list of
:class:`Detection` records anchored to byte offsets within a single input string.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer, RecognizerResult

from app.services.regex_layer import regex_detections
from app.services.unicode_sanitizer import PreTokenizationSanitizer

logger = logging.getLogger(__name__)

# Presidio's ``PatternRecognizer`` defaults to ``IGNORECASE | DOTALL | MULTILINE``,
# which breaks patterns that rely on Title-Case to distinguish entities
# (business names, spaced-letter names). We use MULTILINE+DOTALL but NOT
# IGNORECASE for every custom recognizer in this module.
_CASE_SENSITIVE_FLAGS = re.MULTILINE | re.DOTALL

# Map Presidio entity types → the business-facing types we expose to the UI.
# Any Presidio entity not listed here is dropped (out of scope for MVP).
_TYPE_MAP: dict[str, str] = {
    "PERSON": "person",
    "SPACED_PERSON": "person",
    "EMAIL_ADDRESS": "email",
    "PHONE_NUMBER": "phone",
    "CREDIT_CARD": "account",
    "IBAN_CODE": "account",
    "ACCOUNT_NUMBER": "account",
    "US_SSN": "tax_id",
    "LOCATION": "address",
    "AU_ADDRESS": "address",
    # Business / organisation names — Presidio's spaCy NER labels these as
    # ORGANIZATION. We treat them as their own entity class so they get their
    # own placeholder namespace (``{{ORG_1}}``) and can be synthesised with
    # business-name hints.
    "ORGANIZATION": "organization",
    "ORG": "organization",
    "NRP": "organization",  # spaCy's "nationalities / religious / political" bucket — close enough
}

_MIN_SCORE = 0.4  # below this we ignore the detection

# Form-field reference codes (F-001, F-034, F-075 etc.) that spaCy's NER
# occasionally labels as PERSON in enterprise HR forms. These are structural
# document markers, not PII — drop them before dedupe.
_FORM_FIELD_REF = re.compile(r"^[A-Z]-\d{1,4}$")


@dataclass(frozen=True)
class Detection:
    start: int
    end: int
    entity_type: str  # business type, e.g. "person" / "address"
    score: float
    text: str


def _account_number_recognizer() -> PatternRecognizer:
    # 16-digit numbers grouped as 4-4-4-4 with hyphen/space separators, or
    # as a single 10-20 digit run. Covers claim-form / policy / bank-account
    # identifiers that are not Luhn-valid credit cards.
    return PatternRecognizer(
        supported_entity="ACCOUNT_NUMBER",
        patterns=[
            Pattern(
                name="account_grouped_16",
                regex=r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b",
                score=0.9,
            ),
            Pattern(
                name="account_long_run",
                regex=r"\b\d{10,20}\b",
                score=0.5,
            ),
        ],
        supported_language="en",
        global_regex_flags=_CASE_SENSITIVE_FLAGS,
    )


def _business_name_recognizer() -> PatternRecognizer:
    # Small-business / trade names that Presidio's built-in spaCy NER misses
    # — e.g. "Amica Beauty & MediSpa". Two recognisable patterns:
    #   A) Two title-case runs joined by ``&`` or ``and`` (very high signal
    #      for businesses — humans don't normally have "&" in their names).
    #   B) A title-case run followed by a common business suffix
    #      (Pty Ltd / Inc / LLC / Spa / Clinic / ...).
    title = r"[A-Z][a-zA-Z]+"
    run = rf"{title}(?:\s+{title})*"
    biz_suffix_words = (
        r"(?:Pty(?:\s+Ltd)?|Ltd\.?|Inc\.?|LLC|Corp\.?|Co\.?|"
        r"Spa|MediSpa|Clinic|Salon|Studio|Academy|Group|Partners|Services)"
    )
    amp = Pattern(
        name="biz_ampersand",
        # Only ``&`` — "and" produces too many false positives on people
        # ("John Smith and Mary Jones" is two people, not a firm).
        # Requires a business suffix after the joined name — otherwise
        # "Remote Work & Hybrid Policy", "Security & SSO",
        # "Anti-Harassment & Discrimination Policy" match as orgs.
        regex=rf"\b{run}\s+&\s+{run}\s+{biz_suffix_words}\b",
        score=0.9,
    )
    suffix = Pattern(
        name="biz_suffix",
        regex=(
            rf"\b{run}\s+"
            r"(?:Pty(?:\s+Ltd)?|Ltd\.?|Inc\.?|LLC|Corp\.?|Co\.?|"
            r"Spa|MediSpa|Clinic|Salon|Studio|Academy|Group|Partners|Services)"
            r"\b"
        ),
        score=0.85,
    )
    return PatternRecognizer(
        supported_entity="ORGANIZATION",
        patterns=[amp, suffix],
        supported_language="en",
        global_regex_flags=_CASE_SENSITIVE_FLAGS,
    )


def _spaced_letters_name_recognizer() -> PatternRecognizer:
    # Letter-spaced all-caps names such as `N I C O L E ( N I C K Y ) F L E U R E N`
    # — common on letterheads / title blocks / scanned docs. spaCy's NER treats
    # each letter as its own token and can't recognise it as a name.
    #
    # Match a run of >= 4 single-capital letters separated by single spaces,
    # optionally followed by a parenthesised nickname in the same style, and
    # optionally followed by a further run (surname).
    run = r"[A-Z](?:\s[A-Z]){3,}"
    short_run = r"[A-Z](?:\s[A-Z])+"  # allows shorter nicknames inside parens
    pattern = Pattern(
        name="spaced_letters_name",
        regex=(
            rf"\b{run}"
            rf"(?:\s\(\s*{short_run}\s*\))?"  # optional ( NICKY )
            rf"(?:\s{run})?\b"  # optional surname
        ),
        score=0.9,
    )
    return PatternRecognizer(
        supported_entity="SPACED_PERSON",
        patterns=[pattern],
        supported_language="en",
        global_regex_flags=_CASE_SENSITIVE_FLAGS,
    )


def _au_address_recognizer() -> PatternRecognizer:
    # Pragmatic pattern for the demo: number + street name + street word,
    # optionally followed by `, City STATE postcode`.
    au_address_pattern = Pattern(
        name="au_address",
        # Trailing \b stops the 2-letter street abbreviations (St/Rd/Dr/Pl/Ct/Ln/Ave)
        # matching mid-word — e.g. "ADBE-04471 Harper Stangelund" used to get caught
        # as "04471 Harper St", shadowing the real ENTERPRISE_ID hit for ADBE-04471.
        # (?<!-) on the leading \d+ stops the digits being pulled out of a hyphenated
        # identifier (ADBE-04471 → the 04471 tail).
        regex=(
            r"(?<!-)\b\d+\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+"
            r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Place|Pl|Court|Ct)\b"
            r"(?:,\s+[A-Z][a-zA-Z ]+\s+(?:NSW|VIC|QLD|WA|SA|TAS|ACT|NT)\s+\d{4})?"
        ),
        score=0.85,
    )
    return PatternRecognizer(
        supported_entity="AU_ADDRESS",
        patterns=[au_address_pattern],
        supported_language="en",
        global_regex_flags=_CASE_SENSITIVE_FLAGS,
    )


# Cached Presidio engine. Building one loads the spaCy NLP model
# (``en_core_web_lg`` by default) which is expensive — and ``detect()`` runs
# once per segment, so a fresh engine per call would reload spaCy every time.
# Build it lazily, once. ``_ANALYZER_UNAVAILABLE`` latches True if init fails
# (e.g. the spaCy model is not installed in this environment) so we degrade to
# L1 regex + L2.5 GLiNER instead of raising a 500 on every document.
_ANALYZER: AnalyzerEngine | None = None
_ANALYZER_UNAVAILABLE = False


def _analyzer() -> AnalyzerEngine | None:
    # DET-00: Presidio's built-in AU recognizers (``AuAbnRecognizer``,
    # ``AuAcnRecognizer``, ``AuTfnRecognizer``, ``AuMedicareRecognizer``) are
    # deliberately NOT registered here. Two reasons:
    #   1. They have been disabled by default since presidio-analyzer 2.2.359
    #      (July 2025), so relying on AnalyzerEngine() to load them is a
    #      silent-failure risk.
    #   2. The canonical AU-identifier detection path is L1 regex
    #      (``regex_layer.py``) + L1.5 checksum (``checksum.py``). Registering
    #      the Presidio equivalents would double-detect and complicate overlap
    #      resolution in ``_dedupe_overlaps``.
    # ``test_detector_registry.py`` pins this decision with a regression test.
    global _ANALYZER, _ANALYZER_UNAVAILABLE
    if _ANALYZER is not None or _ANALYZER_UNAVAILABLE:
        return _ANALYZER
    try:
        engine = AnalyzerEngine()
        engine.registry.add_recognizer(_au_address_recognizer())
        engine.registry.add_recognizer(_account_number_recognizer())
        engine.registry.add_recognizer(_spaced_letters_name_recognizer())
        engine.registry.add_recognizer(_business_name_recognizer())
    except Exception:  # noqa: BLE001 — missing spaCy model, NLP init failure, etc.
        _ANALYZER_UNAVAILABLE = True
        logger.warning(
            "Presidio L2 unavailable (spaCy NLP engine failed to load); "
            "falling back to L1 regex + GLiNER detection only. "
            "Install the spaCy model (e.g. en_core_web_lg) to restore L2.",
            exc_info=True,
        )
        return None
    _ANALYZER = engine
    return _ANALYZER


def detect(
    text: str, *, use_gliner: bool = False,
) -> list[Detection]:
    """Multi-layer PII detection pipeline.

    Order:
      * L0 — Unicode sanitization (NFKC + zero-width / bidi strip + homoglyph
        replacement). Detection runs on the sanitised text; offsets are
        mapped back to the original.
      * L1 — Regional regex pack (AU/US/UK/CA/NZ tax / business / health IDs).
      * L2 — Presidio + custom recognisers (PERSON, ORGANIZATION, ADDRESS,
        ACCOUNT_NUMBER, SPACED_PERSON).
      * L2.5 — GLiNER (urchade/gliner_multi_pii-v1) fine-tuned on
        ai4privacy-200k. Opt-in via ``use_gliner``. Locally loaded,
        zero-shot per-entity prompts.
      * Dedupe — within-pipeline overlap resolution (highest score wins).

    ``use_gliner`` defaults to False so existing callers (trust-boundary
    contains_pii check, tests) keep their fast synchronous behaviour. The
    replace path opts in.
    """
    if not text:
        return []

    # L0 — sanitise; we still use the original text for downstream slicing
    # so any offset inside ``detect()`` resolves to the original string.
    sanitised = _sanitise(text)
    scan_text = sanitised.sanitised_text

    detections: list[Detection] = []

    # L1 — regional regex pack.
    for raw in regex_detections(scan_text):
        s = sanitised.map_back(int(raw["start"]))
        e = sanitised.map_back(int(raw["end"]))
        if s is None or e is None or s >= e:
            continue
        detections.append(
            Detection(
                start=s,
                end=e,
                entity_type=str(raw["entity_type"]),
                score=float(raw["score"]),
                text=text[s:e],
            )
        )

    # L2 — Presidio + custom recognisers. Skipped gracefully when the spaCy
    # NLP engine is unavailable (L1 regex + GLiNER still run).
    engine = _analyzer()
    results: list[RecognizerResult] = (
        engine.analyze(
            text=scan_text,
            entities=list({*_TYPE_MAP.keys()}),
            language="en",
            score_threshold=_MIN_SCORE,
        )
        if engine is not None
        else []
    )
    results = _dedupe_overlaps(results)
    for r in results:
        business_type = _TYPE_MAP.get(r.entity_type)
        if not business_type:
            continue
        s = sanitised.map_back(r.start)
        e = sanitised.map_back(r.end)
        if s is None or e is None or s >= e:
            continue
        span = text[s:e]
        # Structural form-field refs (F-002, F-075) sometimes get labelled
        # PERSON by spaCy — drop them.
        if business_type == "person" and _FORM_FIELD_REF.fullmatch(span.strip()):
            continue
        detections.append(
            Detection(
                start=s,
                end=e,
                entity_type=business_type,
                score=float(r.score),
                text=span,
            )
        )

    # L2.5 — GLiNER PII model. Opt-in; silent if model unavailable.
    if use_gliner:
        from app.services.gliner_detector import detect_with_gliner  # noqa: PLC0415
        gliner_result = detect_with_gliner(text)
        detections.extend(gliner_result.detections)

    return _dedupe_detections(detections)


@dataclass(frozen=True)
class _SanitisedText:
    """Result of the L0 unicode pass with offset mapping back to the original."""

    sanitised_text: str
    offset_map: list[int]

    def map_back(self, pos: int) -> int | None:
        """Map a position in ``sanitised_text`` back to the original string.

        ``offset_map[i]`` holds the original-string index of
        ``sanitised_text[i]``. ``pos == len(sanitised_text)`` maps one past
        the last original character covered.
        """
        if pos < 0:
            return None
        if pos == 0:
            return 0 if self.offset_map else 0
        if pos <= len(self.offset_map):
            if pos == len(self.offset_map):
                # One past last char — map to the character after the last
                # kept original index.
                return self.offset_map[-1] + 1 if self.offset_map else 0
            return self.offset_map[pos]
        return None


@lru_cache(maxsize=1)
def _unicode_sanitiser() -> PreTokenizationSanitizer:
    return PreTokenizationSanitizer()


def _sanitise(text: str) -> _SanitisedText:
    result = _unicode_sanitiser().sanitize(text)
    return _SanitisedText(
        sanitised_text=result.sanitized_text,
        offset_map=list(result.offset_map),
    )


# Types that are more specific sub-types of a generic type. When an
# overlapping span has a more-specific type and the score difference is
# within the tolerance, the specific type wins — even if the generic type
# scored slightly higher. This prevents GLiNER's generic "date" label
# (score ~0.85) from clobbering L1 regex's context-anchored "date_of_birth"
# (score 0.90) for the same span.
#
# Keyed by (specific_type, generic_type) — both orderings are valid so we
# store the rule once and check both directions.
_SPECIFICITY_PAIRS: frozenset[tuple[str, str]] = frozenset({
    ("date_of_birth", "date"),
})
# Score gap within which specificity overrides raw score. A gap larger than
# this means the generic detection is genuinely more confident and wins on
# score alone.
_SPECIFICITY_TOLERANCE = 0.15


def _is_more_specific(candidate: "Detection", incumbent: "Detection") -> bool:
    """Return True if ``candidate`` is a more-specific subtype of ``incumbent``
    and the score difference is within :data:`_SPECIFICITY_TOLERANCE`.

    Used to prefer context-anchored types (e.g. ``date_of_birth``) over
    generic ones (e.g. ``date``) when the raw scores are close.
    """
    return (
        (candidate.entity_type, incumbent.entity_type) in _SPECIFICITY_PAIRS
        and (incumbent.score - candidate.score) <= _SPECIFICITY_TOLERANCE
    )


def _dedupe_detections(detections: list[Detection]) -> list[Detection]:
    """Keep the highest-scoring :class:`Detection` when ranges overlap.

    Specificity rule: when a more-specific, keyword-anchored type (e.g.
    ``date_of_birth``) overlaps with a generic type (e.g. ``date``) and the
    score difference is within :data:`_SPECIFICITY_TOLERANCE`, the specific
    type wins regardless of score ordering.  This prevents a GLiNER "date"
    label with a marginally higher score from displacing an L1-regex
    "date_of_birth" hit for the same span.
    """
    if not detections:
        return detections
    sorted_ = sorted(detections, key=lambda d: (d.start, -d.score, -(d.end - d.start)))
    kept: list[Detection] = []
    for det in sorted_:
        if kept and det.start < kept[-1].end:
            # Prefer the higher-scoring detection; on ties, prefer the longer
            # span (captures surrounding context like full addresses).
            better_score = det.score > kept[-1].score
            same_score_longer = (
                det.score == kept[-1].score
                and (det.end - det.start) > (kept[-1].end - kept[-1].start)
            )
            # Specificity override: a more-specific subtype beats a generic
            # type within the tolerance window.
            more_specific = _is_more_specific(det, kept[-1])
            if better_score or same_score_longer or more_specific:
                kept[-1] = det
            continue
        kept.append(det)
    return kept


def _dedupe_overlaps(results: list[RecognizerResult]) -> list[RecognizerResult]:
    """Keep the highest-scoring detection when ranges overlap."""
    sorted_ = sorted(results, key=lambda r: (r.start, -r.score))
    kept: list[RecognizerResult] = []
    for r in sorted_:
        if kept and r.start < kept[-1].end:
            if r.score > kept[-1].score:
                kept[-1] = r
            continue
        kept.append(r)
    return kept


def contains_pii(text: str) -> bool:
    """Defence-in-depth check used by the LLM client before transmission."""
    return len(detect(text)) > 0
