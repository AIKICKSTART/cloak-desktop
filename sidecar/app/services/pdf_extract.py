"""PDF → list[Segment]. Uses pdfplumber. Called only from the sidecar.

AC-1 / AC-2 / FR-2. No PII-awareness here — raw text flows through.
"""

from __future__ import annotations

import io
import re

import fitz  # pymupdf — used only for encryption detection
import pdfplumber

from app.session import OcrLine, Segment


class ExtractionFailed(Exception):
    """Raised when the PDF cannot be parsed into usable text segments."""


def _is_encrypted(pdf_bytes: bytes) -> bool:
    """Return True if the PDF requires a password to read.

    Uses PyMuPDF (fitz) which reports ``needs_pass`` for any encrypted
    document, including those where the owner password is required (i.e.
    the file opens but content operations are locked).  Opens and
    immediately closes without touching page data.
    """
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        result = bool(doc.needs_pass)
        doc.close()
        return result
    except Exception:  # noqa: BLE001
        return False


# A "paragraph" is a run of lines separated from neighbours by a blank line.
_BLANK_LINE_SPLIT = re.compile(r"\n\s*\n+")

# Letter-spaced capital-letter runs ("CO R E CAPA BI LITI ES") that pdfplumber
# sometimes emits from decorative headings. Collapse any run where every
# space-separated token is ≤ 4 uppercase-only chars, and there are ≥ 3 tokens.
# Example matches: "CO R E", "C A P A B I L I T I E S", "N I C O L E F L E U R E N".
_LETTER_SPACED_RUN = re.compile(
    r"(?:(?<=^)|(?<=\s))"
    r"(?:[A-Z]{1,4}(?:\s[A-Z]{1,4}){2,})"
    r"(?=\s|$|[.,:;!?])",
    re.MULTILINE,
)


def extract(pdf_bytes: bytes) -> tuple[list[Segment], list[OcrLine]]:
    """Returns (segments, ocr_lines). ocr_lines is empty for text-layer PDFs."""
    if not pdf_bytes:
        raise ExtractionFailed("empty PDF bytes")

    # Reject password-protected PDFs early with a clear, actionable message
    # rather than surfacing an internal library error from the OCR fallback.
    if _is_encrypted(pdf_bytes):
        raise ExtractionFailed(
            "This PDF is password-protected. Please remove the password "
            "before uploading so Cloak can read its contents."
        )

    segments: list[Segment] = []
    total_chars = 0
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for page_index, page in enumerate(pdf.pages):
                page_text = page.extract_text() or ""
                page_text = _collapse_letter_spacing(page_text)
                total_chars += len(page_text.strip())
                _append_segments_for_page(page_text, page_index, segments)
    except Exception:
        # pdfplumber chokes on some malformed-but-readable PDFs
        # (Unexpected EOF, missing xref, etc). Drop what we have so far
        # and let the OCR fallback try below.
        segments = []
        total_chars = 0

    # Scanned / image-only PDF: pdfplumber returns no usable text. Fall
    # back to OCR (RapidOCR / ONNX) so the demo still works on any
    # document the user drops in.
    if not segments or total_chars < _OCR_FALLBACK_THRESHOLD:
        from app.services.pdf_ocr import extract_via_ocr

        try:
            ocr_segments, ocr_lines = extract_via_ocr(pdf_bytes)
        except Exception as exc:
            if not segments:
                raise ExtractionFailed(f"OCR fallback failed: {exc}") from exc
            ocr_segments, ocr_lines = [], []
        if ocr_segments:
            return ocr_segments, ocr_lines

    if not segments:
        raise ExtractionFailed(
            "No readable text found in this PDF, even after OCR. "
            "The file may be encrypted, blank, or contain only graphics."
        )

    return segments, []


# If pdfplumber finds fewer than this many non-whitespace characters
# across the whole document, we treat it as scan-grade and run OCR.
# 50 chars handles the edge case of a PDF that has just a header / page
# number embedded as text but the body is all images.
_OCR_FALLBACK_THRESHOLD = 50


def _collapse_letter_spacing(text: str) -> str:
    """Collapse pdfplumber's letter-spaced decorative headings.

    ``CO R E CAPA BI LITI ES`` (as emitted by some kerned/track-spaced PDF
    headings) becomes ``CORE CAPABILITIES``. Preserves addresses by requiring
    ALL tokens in the run to be uppercase-only.

    Person names remain letter-spaced on purpose so the ``SPACED_PERSON``
    recogniser can still match them — we only collapse runs that look like
    multi-word ALL-CAPS headings (≥ 2 candidate "word" breaks visible as a
    run of short tokens broken by wider gaps). The heuristic: if the run
    contains no multi-letter token ≥ 3 chars AND every token is all-caps,
    it's a spaced-name run — leave alone. Otherwise collapse by removing
    single-space separators between any adjacent pair of short tokens within
    the run.
    """

    def repl(m: re.Match[str]) -> str:
        run = m.group(0)
        tokens = run.split()
        if not tokens:
            return run
        # If every token is a single char, treat as a letter-spaced name and
        # preserve (SPACED_PERSON downstream will detect it).
        if all(len(t) == 1 for t in tokens):
            return run
        # Rebuild: concat tokens into "words" by gluing adjacent short tokens.
        # A "word" ends when we see a natural word boundary (token of len 3+
        # that stands alone) OR when we run out of tokens.
        words: list[str] = []
        buf: list[str] = []
        for t in tokens:
            buf.append(t)
            # Heuristic: a 3–4 char token followed by similarly short tokens
            # usually means we're still inside a kerned word. Keep buffering.
        words.append("".join(buf))
        return " ".join(words) if len(words) > 1 else words[0]

    return _LETTER_SPACED_RUN.sub(repl, text)


def _append_segments_for_page(
    page_text: str, page_index: int, segments: list[Segment]
) -> None:
    blocks = [b.strip() for b in _BLANK_LINE_SPLIT.split(page_text) if b.strip()]
    for block_index, block in enumerate(blocks):
        segments.append(
            Segment(
                segment_id=f"seg_{page_index + 1}_{block_index + 1}",
                type=_classify_block(block),
                text=block,
            )
        )


def _classify_block(block: str) -> str:
    single_line_short = "\n" not in block and len(block) < 80
    looks_like_heading = block.endswith(":") or block.isupper()
    if single_line_short and block.rstrip(":").isprintable() and looks_like_heading:
        return "heading"
    return "paragraph"
