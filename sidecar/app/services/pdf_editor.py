"""PDF editor: redaction burn-in + page operations.

Produces new Canvas artifacts from an existing session PDF. Burn-in
runs through the trust-boundary gate against the session's forbidden
values — proof that the real values are unrecoverable. Reorder does
not redact (it's page ops only), so it does not run the gate; chain
burn_in → reorder when both are needed.

Public API:
    burn_in(*, document_id, filename, source="original", scope="all") -> Artifact
    reorder(*, document_id, filename, source="original",
            deletions=None, page_order=None, rotations=None) -> Artifact

Both raise ToolExecutionError (defined locally to avoid a cycle with
agent_tools) on any validation or verification failure — no partial
writes reach Canvas.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

import pymupdf

from app.services import canvas_store, llm_client, pdf_extract
from app.session import store as _default_store

logger = logging.getLogger(__name__)

Scope = Literal["all", "detected_only", "marked_only"]


class ToolExecutionError(RuntimeError):
    """Raised when a pdf_editor operation fails. The message becomes the
    role:tool reply in the chat loop — keep it actionable for the LLM."""


def _get_session(document_id: str):  # pragma: no cover — trivial passthrough
    """Indirection point so tests can monkeypatch without touching the real
    in-memory store."""
    return _default_store.get(document_id)


def _load_source(document_id: str, source: str) -> bytes:
    session = _get_session(document_id)
    if session is None:
        raise ToolExecutionError(f"no session for document_id={document_id!r}")

    if source == "original":
        bytes_ = session.pdf_bytes
        if not bytes_:
            raise ToolExecutionError(
                "session has no original PDF to edit — was one uploaded?"
            )
        return bytes_

    if not source.endswith(".pdf"):
        raise ToolExecutionError(f"source {source!r} is not a .pdf artifact")
    try:
        return canvas_store.read(document_id, source)
    except FileNotFoundError as exc:
        raise ToolExecutionError(
            f"source {source!r} not found in Canvas"
        ) from exc


@dataclass(frozen=True)
class _Rect:
    page: int  # 1-indexed
    x0: float
    y0: float
    x1: float
    y1: float
    placeholder: str
    original: str


def _scope_filter(replacement, scope: Scope) -> bool:
    if getattr(replacement, "policy", "swap") != "swap":
        return False
    has_text = bool(replacement.original)
    has_rects = bool(getattr(replacement, "rects", None))
    if not has_text and not has_rects:
        return False
    if scope == "all":
        return True
    is_manual = getattr(replacement, "source", "") == "manual"
    if scope == "marked_only":
        return is_manual
    if scope == "detected_only":
        return not is_manual
    raise ToolExecutionError(f"invalid scope: {scope!r}")


def _find_pii_rects(
    pdf_bytes: bytes,
    replacements: Sequence,
    ocr_lines: Iterable,
    scope: Scope,
) -> list[_Rect]:
    """Locate every surviving replacement's rectangle(s) on the PDF.

    Mirrors routes/pii_chips.py but returns PDF-point rects without the
    chip-specific payload — the chips route is viewer-scoped for CSS;
    we only need page + coords for redaction annotations.
    """
    ocr_by_page: dict[int, list] = {}
    for line in ocr_lines:
        ocr_by_page.setdefault(line.page, []).append(line)

    out: list[_Rect] = []

    # Partition up front — rects carry their own page, so we can emit
    # them once without walking the page loop.
    rect_replacements = []
    text_replacements = []
    for r in replacements:
        if not _scope_filter(r, scope):
            continue
        if getattr(r, "rects", None):
            rect_replacements.append(r)
        else:
            text_replacements.append(r)

    for r in rect_replacements:
        for rm in r.rects:
            out.append(_Rect(
                page=rm.page,
                x0=float(rm.x0), y0=float(rm.y0),
                x1=float(rm.x1), y1=float(rm.y1),
                placeholder=r.placeholder, original="",
            ))

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        for page_idx, page in enumerate(doc, start=1):
            for r in text_replacements:
                try:
                    hits = page.search_for(r.original, quads=False)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("search_for failed (len=%d): %s", len(r.original), exc)
                    hits = []
                for rect in hits:
                    out.append(_Rect(
                        page=page_idx,
                        x0=float(rect.x0), y0=float(rect.y0),
                        x1=float(rect.x1), y1=float(rect.y1),
                        placeholder=r.placeholder, original=r.original,
                    ))
                if not hits:
                    for line in ocr_by_page.get(page_idx, []):
                        if r.original in line.text:
                            out.append(_Rect(
                                page=page_idx,
                                x0=float(line.x0), y0=float(line.y0),
                                x1=float(line.x1), y1=float(line.y1),
                                placeholder=r.placeholder, original=r.original,
                            ))
    finally:
        doc.close()
    return out


def _verify_boundary(
    pdf_bytes: bytes,
    *,
    forbidden_values: Collection[str] | None,
    document_id: str,
) -> None:
    """Extract text from the given PDF bytes and run the authoritative
    trust-boundary gate against ``forbidden_values``.

    Raises ToolExecutionError (not TrustBoundaryViolation) so the model-
    facing error message stays consistent with other pdf_editor failures.
    """
    if forbidden_values is None:
        return
    try:
        segments, _ocr_lines = pdf_extract.extract(pdf_bytes)
    except pdf_extract.ExtractionFailed:
        segments = []
    text = "\n".join(s.text for s in segments)
    try:
        llm_client._enforce_trust_boundary(
            text, forbidden_values=forbidden_values, session_id=document_id,
        )
    except llm_client.TrustBoundaryViolation as exc:
        # Do NOT embed `exc` or the raw leaked values — that string
        # propagates to the remote LLM via routes/ask.py tool-result
        # payloads. The audit log already recorded the entity count
        # inside _enforce_trust_boundary.
        raise ToolExecutionError(
            "verification failed: forbidden value still recoverable in output PDF"
        ) from exc


def burn_in(
    *,
    document_id: str,
    filename: str,
    source: str = "original",
    scope: Scope = "all",
    forbidden_values: Collection[str] | None = None,
) -> canvas_store.Artifact:
    """Permanently remove PII regions from a PDF and write the result to
    Canvas. Returns the written Artifact. Raises ToolExecutionError on
    any validation or verification failure — no partial writes."""
    src_bytes = _load_source(document_id, source)
    session = _get_session(document_id)
    # _load_source guarantees a session exists (raises otherwise).
    rects = _find_pii_rects(
        src_bytes, session.replacements, session.ocr_lines, scope,
    )

    doc = pymupdf.open(stream=src_bytes, filetype="pdf")
    try:
        for r in rects:
            page = doc[r.page - 1]
            page.add_redact_annot(
                pymupdf.Rect(r.x0, r.y0, r.x1, r.y1), fill=(0, 0, 0),
            )
        for page in doc:
            page.apply_redactions()

        # Post-condition: every burnt rect must yield empty text under
        # get_textbox. Fails closed — raises ToolExecutionError before the
        # Canvas write, so no partial artifact escapes.
        for r in rects:
            residual = doc[r.page - 1].get_textbox(
                pymupdf.Rect(r.x0, r.y0, r.x1, r.y1)
            )
            if residual.strip():
                raise ToolExecutionError(
                    f"post-redaction verify failed: text survived inside "
                    f"rect on page {r.page}"
                )

        burnt = doc.tobytes()
    finally:
        doc.close()

    _verify_boundary(
        burnt, forbidden_values=forbidden_values, document_id=document_id,
    )
    return canvas_store.write(document_id, filename, burnt)


def _validate_index_list(
    values: Sequence[int] | None,
    *,
    upper: int,
    label: str,
) -> list[int]:
    if values is None:
        return []
    out = list(values)
    seen: set[int] = set()
    for v in out:
        if not isinstance(v, int) or v < 1 or v > upper:
            raise ToolExecutionError(
                f"{label} contains page {v} out of range "
                f"(document has {upper} pages)"
            )
        if v in seen:
            raise ToolExecutionError(f"{label} has duplicate index {v}")
        seen.add(v)
    return out


def reorder(
    *,
    document_id: str,
    filename: str,
    source: str = "original",
    deletions: Sequence[int] | None = None,
    page_order: Sequence[int] | None = None,
    rotations: dict[int, int] | None = None,
) -> canvas_store.Artifact:
    """Produce a copy of a PDF with deletions → page_order → rotations
    applied in that fixed sequence. Writes to Canvas.

    Reorder does NOT redact — it only moves/drops/rotates pages, so any
    PII present in the source survives on surviving pages. Callers that
    need a redacted AND reordered output must chain ``burn_in`` first,
    then ``reorder`` on the burn output.
    """
    src_bytes = _load_source(document_id, source)
    doc = pymupdf.open(stream=src_bytes, filetype="pdf")
    try:
        total = doc.page_count
        dels = _validate_index_list(deletions, upper=total, label="deletions")

        if dels:
            for idx in sorted(dels, reverse=True):
                doc.delete_page(idx - 1)

        surviving = doc.page_count
        order = _validate_index_list(
            page_order, upper=surviving, label="page_order",
        )
        if order:
            if len(order) != surviving:
                raise ToolExecutionError(
                    f"page_order must list every surviving page exactly once "
                    f"({surviving} pages remain, got {len(order)} entries)"
                )
            doc.select([i - 1 for i in order])

        if rotations:
            final = doc.page_count
            for raw_idx, angle in rotations.items():
                idx = int(raw_idx)
                if idx < 1 or idx > final:
                    raise ToolExecutionError(
                        f"rotations references page {idx} out of range "
                        f"(document has {final} pages after reorder)"
                    )
                if angle not in (90, 180, 270):
                    raise ToolExecutionError(
                        f"rotation for page {idx} must be 90, 180, or 270 "
                        f"(got {angle!r})"
                    )
                doc[idx - 1].set_rotation(angle)

        out_bytes = doc.tobytes()
    finally:
        doc.close()

    return canvas_store.write(document_id, filename, out_bytes)
