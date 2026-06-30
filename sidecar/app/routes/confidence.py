from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.confidence_scorer import score_session
from app.session import store

router = APIRouter()


class ConfidenceResponse(BaseModel):
    documentId: str
    score: float
    entityCoverage: float
    typePreservation: float
    structuralIntegrity: float
    airlockPass: float
    entitiesTotal: int
    entitiesMissingSynthetic: int
    placeholdersRemaining: int
    originalsLeaked: int


@router.get("/confidence/{documentId}", response_model=ConfidenceResponse)
async def confidence_endpoint(documentId: str) -> ConfidenceResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    s = score_session(session)
    return ConfidenceResponse(
        documentId=session.document_id,
        score=s.score,
        entityCoverage=s.entity_coverage,
        typePreservation=s.type_preservation,
        structuralIntegrity=s.structural_integrity,
        airlockPass=s.airlock_pass,
        entitiesTotal=s.entities_total,
        entitiesMissingSynthetic=s.entities_missing_synthetic,
        placeholdersRemaining=s.placeholders_remaining,
        originalsLeaked=s.originals_leaked,
    )
