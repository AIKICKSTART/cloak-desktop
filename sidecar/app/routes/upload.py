from __future__ import annotations

import secrets

from fastapi import APIRouter, File, Form, Header, Request, UploadFile
from pydantic import BaseModel

from app.config import LOOPBACK_HOSTS, NATIVE_LOCAL_ORIGINS, settings
from app.errors import error
from app.session import SourceFormat, store

router = APIRouter()

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB — also enforced pre-read in app.main

_EXT_TO_FORMAT: dict[str, SourceFormat] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
}


class UploadResponse(BaseModel):
    documentId: str
    filename: str
    status: str
    sourceFormat: SourceFormat
    demoSlug: str | None = None


@router.post("/upload", response_model=UploadResponse)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    demo_slug: str | None = Form(default=None),
    x_cloak_demo_token: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> UploadResponse:
    name = (file.filename or "").lower()
    fmt: SourceFormat | None = next(
        (f for ext, f in _EXT_TO_FORMAT.items() if name.endswith(ext)),
        None,
    )
    if fmt is None:
        raise error(
            "UPLOAD_FAILED",
            "Only .pdf, .docx, and .xlsx uploads are supported",
            400,
        )
    data = await file.read()
    if not data:
        raise error("UPLOAD_FAILED", "Uploaded file is empty", 400)
    if len(data) > MAX_UPLOAD_BYTES:
        raise error("UPLOAD_FAILED", "File exceeds 25MB limit", 413)
    chat_allowed = _is_chat_allowed_upload(
        demo_slug=demo_slug,
        demo_token=x_cloak_demo_token,
        authorization=authorization,
        origin=request.headers.get("origin"),
        client_host=request.client.host if request.client else None,
    )
    session = store.create(
        file.filename,
        data,
        demo_slug=demo_slug,
        chat_allowed=chat_allowed,
        source_format=fmt,
    )
    return UploadResponse(
        documentId=session.document_id,
        filename=session.filename,
        status="uploaded",
        sourceFormat=session.source_format,
        demoSlug=session.demo_slug,
    )


def _is_chat_allowed_upload(
    *,
    demo_slug: str | None,
    demo_token: str | None,
    authorization: str | None,
    origin: str | None,
    client_host: str | None,
) -> bool:
    if (
        demo_slug
        and settings.trusted_demo_token
        and demo_token
        and secrets.compare_digest(demo_token, settings.trusted_demo_token)
    ):
        return True

    if settings.local_api_token:
        if not authorization:
            return False
        scheme, _, supplied_token = authorization.partition(" ")
        return (
            scheme.lower() == "bearer"
            and bool(supplied_token)
            and secrets.compare_digest(supplied_token, settings.local_api_token)
        )

    # Token-less sidecar (local dev / externally managed). The Origin header
    # alone is spoofable by any non-browser client (S4), so it is only
    # honoured when the TCP peer is loopback AND no hosted-demo token is
    # configured — hosted deployments sit behind a loopback reverse proxy,
    # where the peer address proves nothing, and gate chat exclusively via
    # CLOAK_TRUSTED_DEMO_TOKEN above.
    return (
        settings.trusted_demo_token is None
        and client_host in LOOPBACK_HOSTS
        and origin in NATIVE_LOCAL_ORIGINS
    )
