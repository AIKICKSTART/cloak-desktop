"""Generate transformed / synthesized PDF variants for arbitrary uploaded PDFs.

The five curated demo packs get their variants at build time by re-running
the pack's reportlab code with different substitution maps. Uploaded PDFs
don't have source — we overlay the transformation directly on the rendered
page using PyMuPDF redaction annotations.

For each (original, replacement) pair in the session:
  - Search every page for the original string (``page.search_for``)
  - For each hit rect, add a redaction annotation with ``text=replacement``
  - ``page.apply_redactions()`` removes the original glyphs and stamps the
    replacement text inside the same rect

This preserves the original layout exactly — every other pixel stays put.
Only the PII sites change. Matches what the demo packs produce via the
source-rebuild approach.

Rendering trade-offs:
  - Font size auto-shrinks if the replacement is wider than the original.
  - If the original spans multiple lines (wrapped text), ``search_for``
    usually returns one rect per visible span and each is handled
    independently; this is the common case.
  - We accept whatever system font PyMuPDF picks by default — matching the
    original's font exactly is brittle and not worth the complexity for a
    demo. The chip style (coloured outline) signals "this is a placeholder".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.session import Session

logger = logging.getLogger(__name__)

# Source Sans 3 matches the frontend + embedded PDF typography so overlay
# text reads continuous with the rest of the document. Path is shared
# with the demo-docs toolkit.
_FONT_PATH = (
    Path(__file__).resolve().parent.parent.parent.parent
    / "demo-docs" / "fonts" / "SourceSans3-Regular.ttf"
)
_OVERLAY_FONT = str(_FONT_PATH) if _FONT_PATH.exists() else None


_VARIANT_FILL = {
    "transformed": (0.94, 0.99, 0.94),  # soft green
    "synthesized": (0.93, 0.96, 1.00),  # soft blue
    "original":    (1.00, 0.95, 0.95),  # soft red (chip only, text kept)
}

_VARIANT_STROKE = {
    "transformed": (0.09, 0.64, 0.29),  # green
    "synthesized": (0.15, 0.39, 0.93),  # blue
    "original":    (0.85, 0.16, 0.11),  # adobe red
}

_VARIANT_TEXT = {
    "transformed": (0.06, 0.40, 0.20),  # dark green
    "synthesized": (0.10, 0.25, 0.64),  # dark blue
    "original":    (0.00, 0.00, 0.00),  # unused — original keeps its ink
}


@dataclass(frozen=True)
class RenderResult:
    pdf_bytes: bytes
    substitutions_applied: int
    substitutions_missed: int


def render_variant(
    pdf_bytes: bytes,
    mapping: dict[str, str],
    *,
    variant: str,
) -> RenderResult:
    """Redact and overlay per ``mapping``; return the mutated PDF bytes.

    ``variant`` selects the chip tone so the user can tell at a glance
    whether they're looking at the placeholder pass or the synthetic twin.
    Unknown variant keys fall back to the transformed palette.
    """
    if variant not in _VARIANT_FILL:
        variant = "transformed"

    fill = _VARIANT_FILL[variant]
    stroke = _VARIANT_STROKE[variant]
    text_rgb = _VARIANT_TEXT[variant]

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    applied = 0
    missed = 0

    # Longest-first so multi-word originals aren't partially eaten by a
    # shorter substring that happens to be in the mapping too.
    items = sorted(mapping.items(), key=lambda kv: -len(kv[0]))

    for page in doc:
        # --- Pass 1: gather every (rect, replacement) hit on this page.
        # Redact with fill only; draw replacement text ourselves below
        # using insert_text (not insert_textbox — textbox drops text when
        # it doesn't fit, leaving empty chips).
        overlays: list[tuple[pymupdf.Rect, str]] = []
        for original, replacement in items:
            if not original or not replacement:
                continue
            try:
                hits = page.search_for(original, quads=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("search_for failed (len=%d): %s", len(original), exc)
                continue
            if not hits:
                missed += 1
                continue
            for rect in hits:
                overlays.append((rect, replacement))

        # Redact: cover original glyphs with the variant's tinted fill.
        for rect, _replacement in overlays:
            page.add_redact_annot(rect, fill=fill)
            applied += 1
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)

        # Pre-register Source Sans 3 once per page so `insert_text`
        # can reference it by name without re-parsing the TTF on each call.
        font_name = "helv"
        if _OVERLAY_FONT:
            try:
                page.insert_font(fontname="SrcSans", fontfile=_OVERLAY_FONT)
                font_name = "SrcSans"
            except Exception as exc:  # noqa: BLE001
                logger.warning("font register failed: %s", exc)

        # --- Pass 2: thin outline + Source Sans 3 overlay text drawn at
        # a baseline point so overflow truncates visibly rather than
        # dropping the whole string.
        for rect, replacement in overlays:
            page.draw_rect(
                rect, color=stroke, width=0.5, fill=None, overlay=True,
            )
            font_size = _fit_font_size(rect, replacement)
            # insert_text anchors at the baseline; bottom-left of the
            # rect with a small upward offset places the glyph baseline
            # roughly centered in the original text's band.
            baseline = pymupdf.Point(
                rect.x0 + 1.5,
                rect.y1 - max(1.0, (rect.height - font_size) / 2),
            )
            try:
                page.insert_text(
                    baseline, replacement,
                    fontsize=font_size,
                    fontname=font_name,
                    color=text_rgb,
                    overlay=True,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "insert_text failed for %r at %s: %s",
                    replacement, rect, exc,
                )

    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return RenderResult(
        pdf_bytes=out,
        substitutions_applied=applied,
        substitutions_missed=missed,
    )


def _fit_font_size(rect: "pymupdf.Rect", text: str) -> float:
    """Pick a font size that fits ``text`` horizontally in ``rect``.

    Falls back to the original rect height × 0.7 if the text is short.
    """
    # Target: text should fit with at worst one row at a comfortable size.
    h = rect.height
    w = rect.width
    base = max(6.0, min(h * 0.72, 10.5))
    # Estimate width at base size (Source Sans 3 avg char ~0.52 em).
    est_width = len(text) * base * 0.52
    if est_width <= w:
        return base
    # Shrink to fit horizontally, with a floor.
    scale = w / max(est_width, 1.0)
    return max(5.5, base * scale)


def build_mapping(session: Session, *, variant: str) -> dict[str, str]:
    """Construct the substitution map from a session for the given variant.

    - transformed: {original → placeholder}
    - synthesized: {original → synthetic twin (or placeholder fallback)}
    - original:    {original → original}  (chip drawn, text not replaced)
    """
    out: dict[str, str] = {}
    for r in session.replacements:
        if r.policy != "swap" or not r.original:
            continue
        if variant == "transformed":
            out[r.original] = r.placeholder
        elif variant == "synthesized":
            synth = session.placeholder_to_synthetic.get(r.placeholder)
            out[r.original] = synth or r.placeholder
        elif variant == "original":
            out[r.original] = r.original
    return out


def render_original_with_chips(
    pdf_bytes: bytes, originals: list[str],
) -> RenderResult:
    """Draw a red chip around each detected PII site in the original PDF,
    WITHOUT replacing the text. Used for the Original tab of uploaded
    PDFs so the user can see where every detected entity is and select
    anything missed for manual marking."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    applied = 0
    missed = 0
    stroke = _VARIANT_STROKE["original"]
    fill = _VARIANT_FILL["original"]

    # Longest-first so multi-word originals aren't partially eaten.
    ordered = sorted({o for o in originals if o}, key=lambda s: -len(s))

    for page in doc:
        drawn_rects: list[pymupdf.Rect] = []
        for original in ordered:
            try:
                hits = page.search_for(original, quads=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("search_for failed (len=%d): %s", len(original), exc)
                continue
            if not hits:
                missed += 1
                continue
            for rect in hits:
                # Skip if this rect is fully inside an already-drawn one
                # (prevents duplicate chips when an LLM + regex both
                # catch the same span at different granularities).
                if any(_contains(d, rect) for d in drawn_rects):
                    continue
                # Slight padding around the text for the chip look.
                chip = pymupdf.Rect(
                    rect.x0 - 1.0, rect.y0 - 0.5,
                    rect.x1 + 1.0, rect.y1 + 0.5,
                )
                # Soft tint fill — subtle; keeps the text readable.
                page.draw_rect(
                    chip, color=stroke, width=0.6, fill=fill,
                    fill_opacity=0.18, overlay=False,
                )
                drawn_rects.append(chip)
                applied += 1

    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return RenderResult(
        pdf_bytes=out,
        substitutions_applied=applied,
        substitutions_missed=missed,
    )


def _contains(outer: "pymupdf.Rect", inner: "pymupdf.Rect") -> bool:
    return (
        outer.x0 <= inner.x0 and outer.y0 <= inner.y0
        and outer.x1 >= inner.x1 and outer.y1 >= inner.y1
    )


def render_all_variants(session: Session) -> dict[str, bytes]:
    """Render all three PDF variants in one pass, keyed by variant name.

    Called by /api/synthesize to warm ``session.rendered_variants`` so the
    workspace's first /api/pdf-variant request is always a cache hit —
    regardless of whether the document was uploaded or demo-launched.
    Unifying the code path also guarantees uploads and demos look
    identical (same fonts, chip colors, layout heuristics).
    """
    originals = [
        r.original for r in session.replacements
        if r.policy == "swap" and r.original
    ]
    transformed_map = build_mapping(session, variant="transformed")
    synthesized_map = build_mapping(session, variant="synthesized")
    return {
        "original": render_original_with_chips(
            session.pdf_bytes, originals,
        ).pdf_bytes,
        "transformed": render_variant(
            session.pdf_bytes, transformed_map, variant="transformed",
        ).pdf_bytes,
        "synthesized": render_variant(
            session.pdf_bytes, synthesized_map, variant="synthesized",
        ).pdf_bytes,
    }
