from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from app.errors import error
from app.session import store

router = APIRouter()


@router.get("/pdf/{documentId}")
async def pdf_endpoint(documentId: str) -> Response:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    return Response(
        content=session.pdf_bytes,
        media_type="application/pdf",
        headers={"cache-control": "private, max-age=60"},
    )
