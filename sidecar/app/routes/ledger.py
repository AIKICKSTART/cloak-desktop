from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.session import store

router = APIRouter()


class LedgerItemDto(BaseModel):
    placeholder: str
    entityType: str
    confidence: float
    source: str
    original: str
    synthetic: str | None = None
    policy: str = "swap"


class LedgerResponse(BaseModel):
    documentId: str
    items: list[LedgerItemDto]


@router.get("/ledger/{documentId}", response_model=LedgerResponse)
async def ledger_endpoint(documentId: str) -> LedgerResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    return LedgerResponse(
        documentId=session.document_id,
        items=[
            LedgerItemDto(
                placeholder=r.placeholder,
                entityType=r.entity_type,
                confidence=r.confidence,
                source=r.source,
                original=r.original,
                synthetic=(
                    None
                    if r.policy == "retain"
                    else session.placeholder_to_synthetic.get(r.placeholder)
                ),
                policy=r.policy,
            )
            for r in session.replacements
        ],
    )
