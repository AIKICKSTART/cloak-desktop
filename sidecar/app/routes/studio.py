"""Local document studio actions.

These endpoints create protected workspace artifacts from the synthetic
document view. They do not call an external model.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services import document_studio
from app.services.llm_client import TrustBoundaryViolation

router = APIRouter()
_ALLOWED_ACTIONS: set[str] = {"excel-model", "word-pack", "pdf-export", "data-email"}


class StudioResponse(BaseModel):
    ok: bool
    filename: str
    mimeType: str
    size: int
    summary: str


@router.post("/studio/{documentId}/{action}", response_model=StudioResponse)
async def run_studio_action(documentId: str, action: str) -> StudioResponse:
    if action not in _ALLOWED_ACTIONS:
        raise error("VALIDATION_ERROR", f"Unknown studio action: {action}", 400)
    try:
        artifact = document_studio.run_action(
            documentId,
            action,  # type: ignore[arg-type]
        )
    except TrustBoundaryViolation as exc:
        raise error("TRUST_BOUNDARY_VIOLATION", str(exc), 400) from exc
    except document_studio.StudioError as exc:
        message = str(exc)
        if message.startswith("No session"):
            raise error("DOCUMENT_NOT_FOUND", message, 404) from exc
        raise error("VALIDATION_ERROR", message, 400) from exc

    return StudioResponse(
        ok=True,
        filename=artifact.filename,
        mimeType=artifact.mime_type,
        size=artifact.size,
        summary=f"Created protected output from synthesized data: {artifact.filename}",
    )
