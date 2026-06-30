"""Error envelope matching PRD §4.3 and openapi.yaml Error schema."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

ErrorCode = Literal[
    "UPLOAD_FAILED",
    "EXTRACTION_FAILED",
    "REPLACEMENT_FAILED",
    "INFERENCE_FAILED",
    "DOCUMENT_NOT_FOUND",
    "TRUST_BOUNDARY_VIOLATION",
    "VALIDATION_ERROR",
]


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str


class ErrorEnvelope(BaseModel):
    error: ErrorBody


def error(code: ErrorCode, message: str, status_code: int) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=ErrorEnvelope(error=ErrorBody(code=code, message=message)).model_dump(),
    )
