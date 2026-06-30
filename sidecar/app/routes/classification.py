from __future__ import annotations

from collections import Counter

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.classifier import SecurityLevel, classify_inventory
from app.session import store

router = APIRouter()


class ClassificationResponse(BaseModel):
    documentId: str
    level: str  # PUBLIC | INTERNAL | CONFIDENTIAL | RESTRICTED
    entityCount: int
    highSeverityCount: int
    entityBreakdown: dict[str, int]
    requiresRedaction: bool


@router.get("/classification/{documentId}", response_model=ClassificationResponse)
async def classification_endpoint(documentId: str) -> ClassificationResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)

    entity_types = [r.entity_type for r in session.replacements]
    level, high = classify_inventory(
        entity_types,
        filename=session.filename,
        text_hint=session.transformed_text or "",
    )
    return ClassificationResponse(
        documentId=session.document_id,
        level=level.value,
        entityCount=len(entity_types),
        highSeverityCount=high,
        entityBreakdown=dict(Counter(entity_types)),
        requiresRedaction=level in (SecurityLevel.CONFIDENTIAL, SecurityLevel.RESTRICTED),
    )
