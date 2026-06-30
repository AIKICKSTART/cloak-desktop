from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.audit import log_replacement
from app.services.replacer import replace_session
from app.session import store

logger = logging.getLogger(__name__)

router = APIRouter()


class DocumentRef(BaseModel):
    documentId: str


class ReplacementDto(BaseModel):
    placeholder: str
    entityType: str
    source: str
    confidence: float


class LlmDetectorStatusDto(BaseModel):
    ran: bool
    reachable: bool
    count: int
    error: str | None = None


class GlinerDetectorStatusDto(BaseModel):
    ran: bool
    reachable: bool
    count: int
    error: str | None = None


class ReplaceResponse(BaseModel):
    documentId: str
    status: str
    replacements: list[ReplacementDto]
    transformedText: str
    sourceFormat: str
    llmDetector: LlmDetectorStatusDto
    glinerDetector: GlinerDetectorStatusDto


@router.post("/replace", response_model=ReplaceResponse)
async def replace_endpoint(body: DocumentRef) -> ReplaceResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    if not session.segments:
        raise error(
            "REPLACEMENT_FAILED",
            "Document has not been extracted yet; call /api/extract first",
            422,
        )
    was_replaced_before = bool(session.transformed_text)
    # replace_session() runs Presidio + GLiNER + an httpx L3 call — all
    # synchronous. Running it inline pins the asyncio event loop for the
    # full pipeline duration, so /api/health and every other request stall
    # behind it. Off-loading to the default executor lets the loop breathe
    # and keeps the sidecar responsive under concurrent demo traffic.
    await asyncio.to_thread(replace_session, session)
    # Burn-log every replacement on the FIRST call only (replace_session is
    # idempotent; skipping here avoids duplicate audit entries).
    if not was_replaced_before:
        for r in session.replacements:
            log_replacement(
                session_id=session.document_id,
                entity_type=r.entity_type,
                original=r.original,
                placeholder=r.placeholder,
                source=r.source,
            )
    return ReplaceResponse(
        documentId=session.document_id,
        status="replaced",
        replacements=[
            ReplacementDto(
                placeholder=r.placeholder,
                entityType=r.entity_type,
                source=r.source,
                confidence=r.confidence,
            )
            for r in session.replacements
        ],
        transformedText=session.transformed_text,
        sourceFormat=session.source_format,
        llmDetector=LlmDetectorStatusDto(
            ran=session.llm_detector_ran,
            reachable=session.llm_detector_reachable,
            count=session.llm_detector_count,
            error=session.llm_detector_error,
        ),
        glinerDetector=GlinerDetectorStatusDto(
            ran=session.gliner_detector_ran,
            reachable=session.gliner_detector_reachable,
            count=session.gliner_detector_count,
            error=session.gliner_detector_error,
        ),
    )
