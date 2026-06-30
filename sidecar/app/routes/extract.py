from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services import format_adapter
from app.services.adobe_forms import export_form_data, is_configured
from app.services.audit import log_extraction
from app.services.docx_extract import DocxExtractionFailed
from app.services.form_fields import extract_acroform_fields
from app.services.pdf_extract import ExtractionFailed
from app.services.xlsx_extract import XlsxExtractionFailed
from app.session import FormFieldRecord, store

router = APIRouter()


class DocumentRef(BaseModel):
    documentId: str


class SegmentDto(BaseModel):
    segmentId: str
    type: str
    text: str


class FormFieldDto(BaseModel):
    name: str
    value: str
    entityType: str
    source: str


class ExtractResponse(BaseModel):
    documentId: str
    status: str
    segments: list[SegmentDto]
    formFields: list[FormFieldDto]
    sourceFormat: str
    demoSlug: str | None = None


@router.post("/extract", response_model=ExtractResponse)
async def extract_endpoint(body: DocumentRef) -> ExtractResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    try:
        session.segments, session.ocr_lines = format_adapter.extract(session)
    except (ExtractionFailed, DocxExtractionFailed, XlsxExtractionFailed) as exc:
        raise error("EXTRACTION_FAILED", str(exc), 422) from exc

    # Form-field extraction: PDF-only. Office formats don't have AcroForms;
    # their structured-input equivalent (XLSX cells, DOCX content controls)
    # is already covered by the segment extraction above.
    fields: list = []
    if session.source_format == "pdf":
        if is_configured():
            fields = await export_form_data(session.pdf_bytes)
        if not fields:
            fields = extract_acroform_fields(session.pdf_bytes)
    session.form_fields = [
        FormFieldRecord(name=f.name, value=f.value, entity_type=f.entity_type, source=f.source)
        for f in fields
    ]

    log_extraction(
        session_id=session.document_id,
        document_id=session.document_id,
        segment_count=len(session.segments),
        form_field_count=len(session.form_fields),
    )

    return ExtractResponse(
        documentId=session.document_id,
        status="extracted",
        segments=[
            SegmentDto(segmentId=s.segment_id, type=s.type, text=s.text)
            for s in session.segments
        ],
        formFields=[
            FormFieldDto(
                name=f.name, value=f.value, entityType=f.entity_type, source=f.source
            )
            for f in session.form_fields
        ],
        sourceFormat=session.source_format,
        demoSlug=session.demo_slug,
    )
