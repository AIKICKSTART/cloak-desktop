from __future__ import annotations

import logging
import secrets
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.config import LOOPBACK_HOSTS, NATIVE_LOCAL_ORIGINS, settings
from app.routes import (
    ask,
    audit,
    canvas,
    classification,
    confidence,
    extract,
    generate,
    ledger,
    models,
    pdf,
    pii_chips,
    pii_mark,
    preview,
    preview_edit,
    replace,
    reveal,
    shutdown,
    studio,
    synthesize,
    upload,
    variant,
)

log = logging.getLogger(__name__)

app = FastAPI(
    title="Cloak Sidecar",
    version="0.1.0",
    description="Local trusted service for PII detection, replacement, and restoration.",
)


def _sidecar_cors_origins() -> list[str]:
    configured = [
        origin.strip()
        for origin in settings.sidecar_cors_origin.split(",")
        if origin.strip()
    ]

    return list(dict.fromkeys([*configured, *NATIVE_LOCAL_ORIGINS]))


app.add_middleware(
    CORSMiddleware,
    allow_origins=_sidecar_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["authorization", "content-type"],
)


@app.middleware("http")
async def enforce_local_api_bearer_token(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    expected_token = settings.local_api_token
    if _requires_local_api_token(request.url.path):
        if expected_token:
            auth_header = request.headers.get("authorization", "")
            scheme, _, supplied_token = auth_header.partition(" ")
            valid = (
                scheme.lower() == "bearer"
                and bool(supplied_token)
                and secrets.compare_digest(supplied_token, expected_token)
            )
            if not valid:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Missing or invalid local API bearer token"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
        elif not _unauthenticated_api_allowed():
            # Fail closed (S1): no token configured + non-loopback bind means a
            # provisioning mistake would otherwise silently serve every /api/*
            # route (including the raw-PII reveal/ledger maps) to the network.
            return JSONResponse(
                status_code=503,
                content={
                    "detail": (
                        "CLOAK_LOCAL_API_TOKEN is not set and SIDECAR_HOST="
                        f"{settings.sidecar_host} is not loopback; refusing to "
                        "serve /api/*. Set CLOAK_LOCAL_API_TOKEN, or set "
                        "CLOAK_ALLOW_UNAUTHENTICATED=1 to run open intentionally."
                    )
                },
            )

    return await call_next(request)


# S28 — reject obviously-oversized bodies before reading them. /upload and
# /preview cap files at 25 MB; the slack covers multipart framing overhead.
# The post-read length checks in those routes remain as the exact backstop.
_MAX_API_BODY_BYTES = upload.MAX_UPLOAD_BYTES + 64 * 1024


@app.middleware("http")
async def reject_oversized_api_bodies(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    if request.url.path.startswith("/api/"):
        content_length = request.headers.get("content-length", "")
        if content_length.isdigit() and int(content_length) > _MAX_API_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={
                    "detail": {
                        "error": {
                            "code": "UPLOAD_FAILED",
                            "message": "Request body exceeds 25MB limit",
                        }
                    }
                },
            )

    return await call_next(request)


def _requires_local_api_token(path: str) -> bool:
    return path.startswith("/api/") and path.rstrip("/") != "/api/health"


def _unauthenticated_api_allowed() -> bool:
    return settings.allow_unauthenticated or settings.sidecar_host in LOOPBACK_HOSTS


def _warn_if_unauthenticated() -> None:
    """S1 — never fail open silently when no local API token is configured."""
    if settings.local_api_token:
        return
    if _unauthenticated_api_allowed():
        log.warning(
            "SECURITY: CLOAK_LOCAL_API_TOKEN is not set — /api/* is served "
            "WITHOUT authentication (bind host %s). Set CLOAK_LOCAL_API_TOKEN "
            "for any non-development use.",
            settings.sidecar_host,
        )
    else:
        log.error(
            "SECURITY: CLOAK_LOCAL_API_TOKEN is not set and SIDECAR_HOST=%s is "
            "not loopback — every /api/* request will be refused with 503. Set "
            "CLOAK_LOCAL_API_TOKEN or CLOAK_ALLOW_UNAUTHENTICATED=1.",
            settings.sidecar_host,
        )


_warn_if_unauthenticated()


app.include_router(upload.router, prefix="/api", tags=["upload"])
app.include_router(extract.router, prefix="/api", tags=["extract"])
app.include_router(replace.router, prefix="/api", tags=["replace"])
app.include_router(ask.router, prefix="/api", tags=["ask"])
app.include_router(ledger.router, prefix="/api", tags=["ledger"])
app.include_router(pdf.router, prefix="/api", tags=["pdf"])
app.include_router(synthesize.router, prefix="/api", tags=["synthesize"])
app.include_router(audit.router, prefix="/api", tags=["audit"])
app.include_router(confidence.router, prefix="/api", tags=["confidence"])
app.include_router(reveal.router, prefix="/api", tags=["reveal"])
app.include_router(classification.router, prefix="/api", tags=["classification"])
app.include_router(preview.router, prefix="/api", tags=["preview"])
app.include_router(preview_edit.router, prefix="/api", tags=["preview-edit"])
app.include_router(variant.router, prefix="/api", tags=["variant"])
app.include_router(models.router, prefix="/api", tags=["models"])
app.include_router(canvas.router, prefix="/api", tags=["canvas"])
app.include_router(generate.router, prefix="/api", tags=["generate"])
app.include_router(studio.router, prefix="/api", tags=["studio"])
app.include_router(pii_mark.router, prefix="/api", tags=["pii-mark"])
app.include_router(pii_chips.router, prefix="/api", tags=["pii-chips"])
app.include_router(shutdown.router, prefix="/api", tags=["shutdown"])


@app.get("/health")
@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "cloak-sidecar"}
