from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services.audit import read_session_events
from app.services.audit_chain import BurnProtocolLog
from app.session import store

router = APIRouter()


class AuditEvent(BaseModel):
    event_id: str
    created_at: str
    entity_type: str
    entity_hash: str
    match_context: str
    severity: str
    chain_hash: str


class AuditResponse(BaseModel):
    documentId: str
    chainValid: bool
    events: list[AuditEvent]


@router.get("/audit/{documentId}", response_model=AuditResponse)
async def audit_endpoint(documentId: str) -> AuditResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    records = read_session_events(documentId)
    valid, _, _ = BurnProtocolLog.verify_chain()
    return AuditResponse(
        documentId=documentId,
        chainValid=valid,
        events=[
            AuditEvent(
                event_id=str(r.get("event_id", "")),
                created_at=str(r.get("created_at", "")),
                entity_type=str(r.get("entity_type", "")),
                entity_hash=str(r.get("entity_hash", "")),
                match_context=str(r.get("match_context", "")),
                severity=str(r.get("severity", "")),
                chain_hash=str(r.get("chain_hash", "")),
            )
            for r in records
        ],
    )
