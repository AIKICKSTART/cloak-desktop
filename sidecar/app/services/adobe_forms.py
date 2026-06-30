"""Optional integration with Adobe PDF Services — Export PDF Form Data.

When ``PDF_SERVICES_CLIENT_ID`` / ``PDF_SERVICES_CLIENT_SECRET`` are set in
the environment, :func:`export_form_data` uploads the PDF to Adobe's managed
endpoint and returns the authoritative ``{field_name: value}`` JSON. Field
names are run through our :func:`classify_field_name` mapper to derive the
entity type.

When the creds are absent the module stays silent (``is_configured()``
returns ``False``) and callers should fall back to the local pypdf path in
:mod:`form_fields`.

Signup: https://developer.adobe.com/document-services/ → Acrobat Services →
Get credentials. Free tier: 500 Document Transactions / month, perpetual.
Export Form Data ≈ 1 transaction per 50 pages.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.config import settings
from app.services.form_fields import FormField, classify

log = logging.getLogger(__name__)


def is_configured() -> bool:
    return bool(settings.adobe_client_id and settings.adobe_client_secret)


async def export_form_data(pdf_bytes: bytes) -> list[FormField]:
    """Run Adobe's Export PDF Form Data job against ``pdf_bytes``.

    Returns an empty list if the SDK is unavailable, the credentials aren't
    configured, or the job fails — callers treat this as "no Adobe data"
    and fall back to the local pypdf path.
    """
    if not is_configured():
        return []
    try:
        return await asyncio.to_thread(_run_sync, pdf_bytes)
    except Exception as exc:  # noqa: BLE001 — pdfservices raises a zoo of errors
        log.warning("Adobe Export Form Data failed: %s", exc)
        return []


def _run_sync(pdf_bytes: bytes) -> list[FormField]:
    """Blocking SDK call — executed in a worker thread by :func:`export_form_data`."""
    # Imports are lazy so the sidecar boots without ``pdfservices-sdk`` when
    # Adobe integration is unused.
    from adobe.pdfservices.operation.auth.service_principal_credentials import (
        ServicePrincipalCredentials,
    )
    from adobe.pdfservices.operation.pdf_services import PDFServices
    from adobe.pdfservices.operation.pdf_services_media_type import (
        PDFServicesMediaType,
    )
    from adobe.pdfservices.operation.pdfjobs.jobs.export_pdf_form_data_job import (
        ExportPDFFormDataJob,
    )
    from adobe.pdfservices.operation.pdfjobs.result.export_pdf_form_data_result import (
        ExportPDFFormDataResult,
    )

    assert settings.adobe_client_id and settings.adobe_client_secret
    creds = ServicePrincipalCredentials(
        client_id=settings.adobe_client_id,
        client_secret=settings.adobe_client_secret,
    )
    svc = PDFServices(credentials=creds)
    asset = svc.upload(input_stream=pdf_bytes, mime_type=PDFServicesMediaType.PDF)
    job = ExportPDFFormDataJob(input_asset=asset)
    location = svc.submit(job)
    result = svc.get_job_result(location, ExportPDFFormDataResult).get_result()
    stream = svc.get_content(result.get_asset()).get_input_stream()
    payload: dict[str, Any] = json.loads(stream.decode("utf-8"))
    return _payload_to_fields(payload)


def _payload_to_fields(payload: dict[str, Any]) -> list[FormField]:
    out: list[FormField] = []
    for name, raw_value in payload.items():
        value = _flatten_value(raw_value)
        if not value:
            continue
        entity_type = classify(name, value)
        if not entity_type:
            continue
        out.append(
            FormField(
                name=name, value=value, entity_type=entity_type, source="adobe_export"
            )
        )
    return out


def _flatten_value(raw: object) -> str:
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple)):
        return ", ".join(str(x) for x in raw if x)
    return str(raw).strip()
