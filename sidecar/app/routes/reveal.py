"""Reveal originals for the current session.

Used by the UI's "Reveal originals in answer" toggle. The browser never
holds the originals until the user explicitly asks for them — this endpoint
is a session-scoped ``synthetic → original`` map that the chat panel applies
client-side when toggled.

Logically this is the same trust surface as the session storage (localhost
sidecar, RAM only), so no new exposure.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.config import LOOPBACK_HOSTS, settings
from app.errors import error
from app.services.phi_mapper import reverse_lookup
from app.session import store

router = APIRouter()


class RevealItem(BaseModel):
    synthetic: str
    original: str


class RevealResponse(BaseModel):
    documentId: str
    items: list[RevealItem]


@router.get("/reveal/{documentId}", response_model=RevealResponse)
async def reveal_endpoint(documentId: str, request: Request) -> RevealResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    if not _reveal_allowed(request, chat_allowed=session.chat_allowed):
        raise HTTPException(
            status_code=403,
            detail="Reveal is not available for untrusted sessions",
        )
    mapping = reverse_lookup(session)
    return RevealResponse(
        documentId=session.document_id,
        items=[RevealItem(synthetic=s, original=o) for s, o in mapping.items()],
    )


def _reveal_allowed(request: Request, *, chat_allowed: bool) -> bool:
    """The de-anonymisation map must never reach an untrusted caller (S30).

    Allowed when the request already passed the bearer middleware (token
    configured), when the session was created through a trusted path
    (``chat_allowed``: trusted demo launch or authenticated upload), or for
    pure local development: loopback peer with no hosted-demo token
    configured.  Behind a hosted reverse proxy the peer is always loopback,
    so the ``trusted_demo_token is None`` condition keeps the loopback
    fallback dead on hosted deployments.
    """
    if settings.local_api_token:
        return True
    if chat_allowed:
        return True
    client_host = request.client.host if request.client else None
    return settings.trusted_demo_token is None and client_host in LOOPBACK_HOSTS
