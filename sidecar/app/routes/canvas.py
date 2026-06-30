"""Canvas artifact endpoints.

The agent (pi subprocess) writes files to a per-session scratchpad via its
built-in ``write`` tool. The frontend polls / fetches from these endpoints
to render the Canvas tab.

``GET /api/canvas/{docId}``          → list artifacts
``GET /api/canvas/{docId}/{filename}``→ raw bytes (for download / inline render)
``POST /api/canvas/{docId}/write``    → accept external writes (multimodal generators)
"""

from __future__ import annotations

import base64

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel

from app.errors import error
from app.services import canvas_store
from app.session import store

router = APIRouter()


class ArtifactDto(BaseModel):
    filename: str
    mimeType: str
    size: int
    createdAt: float


class CanvasListResponse(BaseModel):
    documentId: str
    artifacts: list[ArtifactDto]
    sessionPath: str


class WriteRequest(BaseModel):
    documentId: str
    filename: str
    # Either raw text or base64 bytes. UI / generators should prefer base64
    # for binary content.
    content: str | None = None
    contentBase64: str | None = None


class WriteResponse(BaseModel):
    documentId: str
    artifact: ArtifactDto


@router.get("/canvas/{documentId}", response_model=CanvasListResponse)
async def list_canvas(documentId: str) -> CanvasListResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    artifacts = [
        ArtifactDto(
            filename=a.filename, mimeType=a.mime_type,
            size=a.size, createdAt=a.created_at,
        )
        for a in canvas_store.list_artifacts(documentId)
    ]
    return CanvasListResponse(
        documentId=documentId,
        artifacts=artifacts,
        sessionPath=canvas_store.session_path(documentId),
    )


# Artifact mime types that a browser will execute as active content if served
# inline at the app origin (agent-authored, document-injection-steerable). We
# force these to download instead of render (audit S20).
_ACTIVE_MIME_PREFIXES = ("text/html", "image/svg", "application/xhtml")


@router.get("/canvas/{documentId}/{filename}")
async def read_canvas(documentId: str, filename: str) -> Response:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    try:
        data = canvas_store.read(documentId, filename)
    except ValueError as exc:
        raise error("VALIDATION_ERROR", str(exc), 400) from exc
    except FileNotFoundError as exc:
        raise error("DOCUMENT_NOT_FOUND", f"No artifact: {filename}", 404) from exc
    mime = canvas_store.guess_mime(filename)
    # nosniff on everything so a non-html mime can't be sniffed into html;
    # attachment on active types so a direct top-level load can't execute
    # script at the app origin (the sandboxed iframe preview fetches the bytes
    # and renders separately, so it is unaffected).
    headers = {
        "cache-control": "private, max-age=10",
        "x-content-type-options": "nosniff",
    }
    if mime.startswith(_ACTIVE_MIME_PREFIXES):
        headers["content-disposition"] = f'attachment; filename="{filename}"'
    return Response(content=data, media_type=mime, headers=headers)


@router.post("/canvas/{documentId}/write", response_model=WriteResponse)
async def write_canvas(documentId: str, body: WriteRequest) -> WriteResponse:
    session = store.get(documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {documentId}", 404)
    if body.contentBase64 is not None:
        try:
            data = base64.b64decode(body.contentBase64)
        except Exception as exc:  # noqa: BLE001
            raise error("VALIDATION_ERROR", f"invalid base64: {exc}", 400) from exc
    elif body.content is not None:
        data = body.content.encode("utf-8")
    else:
        raise error(
            "VALIDATION_ERROR",
            "Provide either content (text) or contentBase64 (binary).",
            400,
        )
    try:
        artifact = canvas_store.write(documentId, body.filename, data)
    except ValueError as exc:
        raise error("VALIDATION_ERROR", str(exc), 400) from exc
    return WriteResponse(
        documentId=documentId,
        artifact=ArtifactDto(
            filename=artifact.filename, mimeType=artifact.mime_type,
            size=artifact.size, createdAt=artifact.created_at,
        ),
    )
