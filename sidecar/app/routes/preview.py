"""Preview endpoint — run the full redaction pipeline on an uploaded PDF
WITHOUT persisting anything to the session store.

This is the "nothing stored yet" trust moment from the demo brief. The user
drops a file, sees the classification + sample transformed text, and
confirms before anything is committed.
"""

from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel

from app.errors import error
from app.services import format_adapter
from app.services.adobe_forms import export_form_data, is_configured
from app.services.classifier import SecurityLevel, classify_inventory
from app.services.docx_extract import DocxExtractionFailed
from app.services.form_fields import extract_acroform_fields
from app.services.pdf_extract import ExtractionFailed
from app.services.replacer import replace_session
from app.services.xlsx_extract import XlsxExtractionFailed
from app.session import FormFieldRecord, Session, SourceFormat

router = APIRouter()

_MAX_BYTES = 25 * 1024 * 1024  # 25 MB — same ceiling as /upload
_SAMPLE_CHARS = 800  # snippet returned to the user for visual inspection

_EXT_TO_FORMAT: dict[str, SourceFormat] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
}


class PreviewReplacement(BaseModel):
    placeholder: str
    entityType: str
    source: str
    confidence: float


class PreviewResponse(BaseModel):
    filename: str
    level: str
    entityCount: int
    highSeverityCount: int
    entityBreakdown: dict[str, int]
    requiresRedaction: bool
    transformedSample: str
    replacements: list[PreviewReplacement]
    sampleTruncated: bool
    sourceFormat: str


@router.post("/preview", response_model=PreviewResponse)
async def preview_endpoint(file: UploadFile = File(...)) -> PreviewResponse:
    name = (file.filename or "").lower()
    fmt: SourceFormat | None = next(
        (f for ext, f in _EXT_TO_FORMAT.items() if name.endswith(ext)),
        None,
    )
    if fmt is None:
        raise error(
            "UPLOAD_FAILED",
            "Only .pdf, .docx, and .xlsx previews are supported",
            400,
        )
    data = await file.read()
    if not data:
        raise error("UPLOAD_FAILED", "Uploaded file is empty", 400)
    if len(data) > _MAX_BYTES:
        raise error("UPLOAD_FAILED", "File exceeds 25MB limit", 413)

    # Ephemeral session — NEVER passed to store.create(). Lives for this request only.
    ephemeral = Session(
        document_id="preview", filename=file.filename, pdf_bytes=data,
        source_format=fmt,
    )

    try:
        ephemeral.segments, ephemeral.ocr_lines = format_adapter.extract(ephemeral)
    except (ExtractionFailed, DocxExtractionFailed, XlsxExtractionFailed) as exc:
        raise error("EXTRACTION_FAILED", str(exc), 422) from exc

    # Form fields are PDF-only.
    fields: list = []
    if fmt == "pdf":
        if is_configured():
            fields = await export_form_data(data)
        if not fields:
            fields = extract_acroform_fields(data)
    ephemeral.form_fields = [
        FormFieldRecord(name=f.name, value=f.value, entity_type=f.entity_type, source=f.source)
        for f in fields
    ]

    replace_session(ephemeral)

    entity_types = [r.entity_type for r in ephemeral.replacements]
    level, high = classify_inventory(
        entity_types,
        filename=ephemeral.filename,
        text_hint=ephemeral.transformed_text,
    )

    full = ephemeral.transformed_text
    truncated = len(full) > _SAMPLE_CHARS
    sample = full[:_SAMPLE_CHARS] + ("…" if truncated else "")

    return PreviewResponse(
        filename=file.filename,
        level=level.value,
        entityCount=len(ephemeral.replacements),
        highSeverityCount=high,
        entityBreakdown=dict(Counter(entity_types)),
        requiresRedaction=level in (SecurityLevel.CONFIDENTIAL, SecurityLevel.RESTRICTED),
        transformedSample=sample,
        replacements=[
            PreviewReplacement(
                placeholder=r.placeholder,
                entityType=r.entity_type,
                source=r.source,
                confidence=r.confidence,
            )
            for r in ephemeral.replacements
        ],
        sampleTruncated=truncated,
        sourceFormat=fmt,
    )
