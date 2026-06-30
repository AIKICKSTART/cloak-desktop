"""OCR fallback for scanned / image-only PDFs.

When ``pdf_extract.extract`` finds no embedded text (typical for scanned
documents), this module rasterises each page and runs RapidOCR (ONNX) to
recover text. RapidOCR is pure-Python (onnxruntime + opencv) so the
sidecar stays portable across Windows dev / Linux VPS without a system
Tesseract install.

Models are lazy-loaded on first call (~50 MB download cached under the
rapidocr_onnxruntime package). Subsequent calls reuse the singleton.

Returns segments AND per-line bounding boxes in PDF-point space so the
chip endpoint can locate entities on scanned PDFs (where the PDF text
layer is empty and ``page.search_for`` returns nothing).
"""

from __future__ import annotations

from threading import Lock

import fitz  # pymupdf
import numpy as np

from app.session import OcrLine, Segment

_OCR = None
_OCR_LOCK = Lock()
_OCR_DPI = 200
# Pixels-per-PDF-point at our rasterisation DPI. PDF user-space is 72 dpi.
_PX_PER_POINT = _OCR_DPI / 72.0


def _get_ocr():  # type: ignore[no-untyped-def]
    global _OCR
    if _OCR is not None:
        return _OCR
    with _OCR_LOCK:
        if _OCR is None:
            from rapidocr_onnxruntime import RapidOCR

            _OCR = RapidOCR()
    return _OCR


def _polygon_to_pdf_rect(polygon) -> tuple[float, float, float, float]:
    """Convert a RapidOCR pixel polygon (4 points) to a PDF-point rect.

    RapidOCR returns ``[[x0,y0],[x1,y1],[x2,y2],[x3,y3]]`` in image
    pixel coordinates at our rasterisation DPI. We collapse to an
    axis-aligned bbox and divide through to PDF points.
    """
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return (
        min(xs) / _PX_PER_POINT,
        min(ys) / _PX_PER_POINT,
        max(xs) / _PX_PER_POINT,
        max(ys) / _PX_PER_POINT,
    )


def extract_via_ocr(pdf_bytes: bytes) -> tuple[list[Segment], list[OcrLine]]:
    """Rasterise every page and OCR. Returns (segments, ocr_lines).

    Each OCR line becomes one ``Segment`` (paragraph type) so the
    downstream detector sees the same shape as pdfplumber output, plus
    one ``OcrLine`` carrying the PDF-point bounding box for chip
    placement.
    """
    if not pdf_bytes:
        return [], []

    ocr = _get_ocr()
    segments: list[Segment] = []
    ocr_lines: list[OcrLine] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_index, page in enumerate(doc):
            pix = page.get_pixmap(dpi=_OCR_DPI)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, pix.n
            )
            if pix.n == 4:
                img = img[:, :, :3]
            result, _ = ocr(img)
            if not result:
                continue
            for box_index, item in enumerate(result):
                # item = [polygon, text, confidence]
                text = (item[1] or "").strip()
                if not text:
                    continue
                segments.append(
                    Segment(
                        segment_id=f"seg_{page_index + 1}_ocr_{box_index + 1}",
                        type="paragraph",
                        text=text,
                    )
                )
                try:
                    x0, y0, x1, y1 = _polygon_to_pdf_rect(item[0])
                except (TypeError, IndexError, ValueError):
                    continue
                ocr_lines.append(
                    OcrLine(
                        page=page_index + 1,
                        x0=x0,
                        y0=y0,
                        x1=x1,
                        y1=y1,
                        text=text,
                    )
                )
    return segments, ocr_lines
