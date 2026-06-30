from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.errors import error
from app.services import llm_client as llm
from app.services.phi_mapper import phi_map_session
from app.services.variant_renderer import render_all_variants
from app.session import store

router = APIRouter()


class DocumentRef(BaseModel):
    documentId: str


class SyntheticItem(BaseModel):
    placeholder: str
    synthetic: str


class SynthesizeResponse(BaseModel):
    documentId: str
    status: str
    synthetics: list[SyntheticItem]
    synthesizedText: str
    generator: str  # "phi_mapper" | "nemotron"


@router.post("/synthesize", response_model=SynthesizeResponse)
async def synthesize_endpoint(body: DocumentRef) -> SynthesizeResponse:
    session = store.get(body.documentId)
    if not session:
        raise error("DOCUMENT_NOT_FOUND", f"No session for {body.documentId}", 404)
    if not session.transformed_text:
        raise error(
            "REPLACEMENT_FAILED",
            "Document has not been replaced yet; call /api/replace first",
            422,
        )

    # Primary path: deterministic, offline, session-scoped HMAC+Faker.
    # Always works, always fast, zero trust-boundary risk.
    mapping = phi_map_session(session)

    # Eager pre-render so the first /api/pdf-variant request on any tab
    # is a cache hit. PDF-only — office formats render fast on demand.
    if session.source_format == "pdf":
        session.rendered_variants.update(render_all_variants(session))

    return SynthesizeResponse(
        documentId=session.document_id,
        status="synthesized",
        synthetics=[SyntheticItem(placeholder=k, synthetic=v) for k, v in mapping.items()],
        synthesizedText=session.synthesized_text,
        generator="phi_mapper",
    )
