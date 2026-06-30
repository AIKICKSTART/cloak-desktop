"""Multimodal generation endpoints — image / music / video via MiniMax.

Each endpoint takes a natural-language prompt, calls MiniMax's media API,
and drops the result into the session's Canvas scratchpad so the frontend
Canvas tab auto-renders it.

The user's prompt is concatenated with optional session-synthetic context
(never raw PII) so the model has something to work with. The raw-PII
scan is enforced via ``_enforce_trust_boundary`` before any outbound HTTP
call.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services import minimax_media
from app.services.llm_client import TrustBoundaryViolation, _enforce_trust_boundary
from app.session import store

logger = logging.getLogger(__name__)

router = APIRouter()


class GenerateRequest(BaseModel):
    documentId: str
    prompt: str


class GenerateResponse(BaseModel):
    ok: bool
    filename: str | None = None
    mimeType: str | None = None
    error: str | None = None


def _assert_trust_boundary(prompt: str) -> None:
    """Raise if the prompt contains raw PII. Prompts should be built from
    synthesised context; this is defense-in-depth."""
    try:
        _enforce_trust_boundary(prompt)
    except TrustBoundaryViolation as exc:
        raise error("TRUST_BOUNDARY_VIOLATION", str(exc), 400) from exc


@router.post("/generate/image", response_model=GenerateResponse)
async def generate_image(body: GenerateRequest) -> GenerateResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    _assert_trust_boundary(body.prompt)
    result = await minimax_media.generate_image(body.documentId, body.prompt)
    return GenerateResponse(
        ok=result.ok,
        filename=result.filename,
        mimeType=result.mime_type,
        error=result.error,
    )


@router.post("/generate/music", response_model=GenerateResponse)
async def generate_music(body: GenerateRequest) -> GenerateResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    _assert_trust_boundary(body.prompt)
    result = await minimax_media.generate_music(body.documentId, body.prompt)
    return GenerateResponse(
        ok=result.ok,
        filename=result.filename,
        mimeType=result.mime_type,
        error=result.error,
    )


@router.post("/generate/video", response_model=GenerateResponse)
async def generate_video(body: GenerateRequest) -> GenerateResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    _assert_trust_boundary(body.prompt)
    result = await minimax_media.generate_video(body.documentId, body.prompt)
    return GenerateResponse(
        ok=result.ok,
        filename=result.filename,
        mimeType=result.mime_type,
        error=result.error,
    )
