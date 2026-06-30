"""Apply detector results as session-stable placeholders across segments.

AC-4: sensitive values replaced with typed placeholders.
AC-5: same true value in one session ⇒ same placeholder every time.
"""

from __future__ import annotations

import re

from app.config import settings
from app.services.detector import Detection, detect
from app.services.policy import policy_for
from app.session import Replacement, Segment, Session

_MASK_MIN_LEN = 4  # mirrors _FORBIDDEN_MIN_LEN in llm_client
_WORD_SHAPED = re.compile(r"\w+")


def replace_session(session: Session) -> tuple[list[Replacement], str]:
    """Detect + replace across all segments in the session. Idempotent.

    Form-field values (from AcroForm / Adobe Export Form Data) are pre-minted
    as high-confidence placeholders BEFORE Presidio runs. Any occurrence of
    those values in body text inherits the same placeholder via the session
    stable-mapping rule (AC-5).

    If ``session.transformed_text`` is already populated, returns the existing
    state unchanged.
    """
    if session.transformed_text:
        return session.replacements, session.transformed_text

    _prime_from_form_fields(session)

    # L2.5 — GLiNER PII model. Cheap local inference, once per document.
    gliner_hits = _run_gliner_detector_once(session)

    transformed_segments: list[str] = []
    for segment in session.segments:
        transformed = _replace_segment(
            segment, session,
            gliner_hits=gliner_hits,
        )
        transformed_segments.append(transformed)

    session.transformed_text = "\n\n".join(transformed_segments)

    # Sweeper: any remaining literal occurrence of a known SWAP original
    # gets substituted with its session-stable placeholder. Catches the case
    # where Presidio's NER detected an entity in one segment but missed the
    # same string in another.
    session.transformed_text = _sweep_remaining_originals(session)

    return session.replacements, session.transformed_text


def _sweep_remaining_originals(session: Session) -> str:
    """Second-pass replacement over the combined transformed text.

    Only replaces literal originals for SWAP-policy entries, and only when
    the original is at least 4 chars so we don't chew through common short
    substrings like state abbreviations or postcodes.
    """
    text = session.transformed_text
    # Build (original, placeholder) pairs, longest-first so "John Smith"
    # wins over "John" when both are present.
    swap_items = [
        (r.original, r.placeholder)
        for r in session.replacements
        if r.policy == "swap" and r.original and len(r.original) >= 4
    ]
    swap_items.sort(key=lambda pair: -len(pair[0]))
    for original, placeholder in swap_items:
        text = text.replace(original, placeholder)
    return text


def _prime_from_form_fields(session: Session) -> None:
    """Pre-register every form field value with a stable placeholder.

    This ensures form-defined PII is always replaced, even when the same value
    doesn't appear in body text or when Presidio's NER would miss it. The
    ``source`` on the minted ``Replacement`` reflects where the field was
    extracted from (``acroform`` vs ``adobe_export``) so the Pipeline Status
    chips can count + light the correct layer.
    """
    for field in session.form_fields:
        det = _FakeDetection(
            text=field.value,
            entity_type=field.entity_type,
            score=0.99,  # form fields are authoritative — highest confidence
            source=field.source,
        )
        _get_or_mint_placeholder(det, session)


class _FakeDetection:
    """Lightweight stand-in for :class:`Detection` that ``_get_or_mint_placeholder``
    can consume. Used when we're not coming from a text scan."""

    def __init__(
        self, text: str, entity_type: str, score: float,
        source: str = "rule+model",
    ) -> None:
        self.text = text
        self.entity_type = entity_type
        self.score = score
        self.source = source


def _run_gliner_detector_once(session: Session) -> list[Detection]:
    """Single L2.5 call for the whole document. Populates session telemetry."""
    if not settings.enable_gliner_detector:
        session.gliner_detector_ran = False
        return []
    from app.services.gliner_detector import detect_with_gliner  # noqa: PLC0415
    full_text = "\n\n".join(seg.text for seg in session.segments)
    result = detect_with_gliner(full_text)
    session.gliner_detector_ran = True
    session.gliner_detector_reachable = result.reachable
    session.gliner_detector_error = result.error
    session.gliner_detector_count = result.count
    return result.detections


def _llm_hits_in_segment(
    segment_text: str, llm_hits: list[Detection],
) -> list[Detection]:
    """Re-anchor document-level LLM detections to a single segment's offsets."""
    out: list[Detection] = []
    for hit in llm_hits:
        if not hit.text:
            continue
        start = 0
        while True:
            idx = segment_text.find(hit.text, start)
            if idx == -1:
                break
            out.append(Detection(
                start=idx,
                end=idx + len(hit.text),
                entity_type=hit.entity_type,
                score=hit.score,
                text=hit.text,
            ))
            start = idx + len(hit.text)
    return out


def _replace_segment(
    segment: Segment, session: Session, *,
    gliner_hits: list[Detection] | None = None,
) -> str:
    dets = list(detect(segment.text))
    dets.extend(_form_field_detections(segment.text, session))
    if gliner_hits:
        dets.extend(_llm_hits_in_segment(segment.text, gliner_hits))
    dets = _dedupe_detections_in_segment(dets)
    # Right-to-left so earlier indices stay valid as we splice.
    dets.sort(key=lambda d: d.start, reverse=True)
    text = segment.text
    for det in dets:
        if policy_for(det.entity_type) == "retain":
            # Calc-critical value: inventory it for the ledger / Pipeline Status
            # but DO NOT splice. The LLM needs to see this value unchanged.
            _record_retained(det, session)
            continue
        placeholder = _get_or_mint_placeholder(det, session)
        text = text[: det.start] + placeholder + text[det.end :]
    return text


def _record_retained(det: Detection, session: Session) -> None:
    """Add a RETAIN-policy replacement row for an unchanged value.

    Idempotent per original value within a session: we keep a single entry
    per distinct retained value so the ledger stays clean.
    """
    key = f"retain:{_canonicalize(det.text)}"
    if key in session.value_to_placeholder:
        return
    session.value_to_placeholder[key] = det.text  # marker, not a placeholder
    session.replacements.append(
        Replacement(
            placeholder=det.text,  # no substitution — placeholder == original
            entity_type=det.entity_type,
            original=det.text,
            confidence=det.score,
            source="rule+model",
            policy="retain",
        )
    )


def _form_field_detections(text: str, session: Session) -> list[Detection]:
    """Locate every occurrence of a form field value in ``text``.

    Returns ``Detection`` rows with the field's entity type and a high score
    so it wins any tie with Presidio.
    """
    out: list[Detection] = []
    for field in session.form_fields:
        if not field.value:
            continue
        start = 0
        while True:
            idx = text.find(field.value, start)
            if idx == -1:
                break
            out.append(
                Detection(
                    start=idx,
                    end=idx + len(field.value),
                    entity_type=field.entity_type,
                    score=0.99,
                    text=field.value,
                )
            )
            start = idx + len(field.value)
    return out


def _dedupe_detections_in_segment(detections: list[Detection]) -> list[Detection]:
    """Keep the highest-scoring detection when ranges overlap within one segment."""
    sorted_ = sorted(detections, key=lambda d: (d.start, -d.score))
    kept: list[Detection] = []
    for det in sorted_:
        if kept and det.start < kept[-1].end:
            if det.score > kept[-1].score:
                kept[-1] = det
            continue
        kept.append(det)
    return kept


def _get_or_mint_placeholder(det: Detection, session: Session) -> str:
    key = _canonicalize(det.text)
    existing = session.value_to_placeholder.get(key)
    if existing:
        return existing

    count = session.type_counters.get(det.entity_type, 0) + 1
    session.type_counters[det.entity_type] = count
    placeholder = f"{{{{{det.entity_type.upper()}_{count}}}}}"
    session.value_to_placeholder[key] = placeholder
    session.replacements.append(
        Replacement(
            placeholder=placeholder,
            entity_type=det.entity_type,
            original=det.text,
            confidence=det.score,
            source=getattr(det, "source", "rule+model"),
            policy="swap",
        )
    )
    return placeholder


def _canonicalize(value: str) -> str:
    """Collapse whitespace and casing so ``John Smith`` and ``john  smith`` map together."""
    return " ".join(value.lower().split())


def placeholder_to_value_map(session: Session) -> dict[str, str]:
    """Inverse map used by the restorer to substitute tokens back."""
    return {r.placeholder: r.original for r in session.replacements}


def mask_originals(text: str, session: Session) -> str:
    """Replace any known swap-policy original in ``text`` with its synthetic.

    Trust-boundary defence: a user's chat question can legitimately contain
    values the detector has already classified as sensitive (e.g. "tell me
    about the Sydney office"). Without this pass, those originals cross the
    boundary verbatim and the outbound guard blocks transmission.

    Longest-first, case-insensitive word-boundary for word-shaped originals
    ("Sydney" → "Lisatown NSW 2981"), literal substring otherwise
    (emails, phone numbers, account numbers).

    Falls back to the placeholder when no synthetic is available yet
    (session where ``/synthesize`` hasn't been called).
    """
    swaps = [
        r for r in session.replacements
        if r.policy == "swap" and r.original and len(r.original) >= _MASK_MIN_LEN
    ]
    swaps.sort(key=lambda r: -len(r.original))
    for rep in swaps:
        sub = session.placeholder_to_synthetic.get(rep.placeholder) or rep.placeholder
        if _WORD_SHAPED.fullmatch(rep.original):
            text = re.sub(
                rf"\b{re.escape(rep.original)}\b", sub, text, flags=re.IGNORECASE,
            )
        else:
            text = text.replace(rep.original, sub)
    return text
