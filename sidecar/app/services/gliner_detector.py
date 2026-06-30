"""L2.5 — GLiNER PII detector.

GLiNER (Generalist and Lightweight Model for NER) is a transformer-based
NER that takes entity types as RUNTIME arguments. The model we use is
`urchade/gliner_multi_pii-v1` — fine-tuned on ai4privacy-200k + related
datasets. Published benchmarks: 92-96% precision on PII tasks.

Why L2.5 (between Presidio and Nemotron):
  * Fast (~100-500 ms on CPU for a page, ms on GPU). Presidio covers the
    long tail of built-in types via spaCy; GLiNER covers ai4privacy
    types with higher recall. Nemotron still runs at L3 for exotic /
    custom identifiers the supervised model wasn't trained on.
  * Runs locally — model weights cache under ``~/.cache/huggingface``.
    Trust boundary unchanged (no network at inference).

Resilience: if the model fails to download or load (first run with no
network, or corrupted cache), :func:`detect_with_gliner` returns ``[]``
and the upstream pipeline keeps working via L1+L2+L3.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from typing import Any

from app.services.detector import Detection

logger = logging.getLogger(__name__)


# Mapping from GLiNER's ai4privacy label set → our business-facing entity
# types (same taxonomy the replacer + frontend use). GLiNER's label
# vocabulary for multi_pii-v1 is larger than this; anything not mapped
# here gets dropped as out-of-scope for the two-policy token map.
_LABEL_MAP: dict[str, str] = {
    # People
    "person": "person",
    "firstname": "person",
    "middlename": "person",
    "lastname": "person",
    "fullname": "person",
    "name": "person",
    "username": "person",
    # Contact
    "email": "email",
    "phone number": "phone",
    "phone": "phone",
    "phonenumber": "phone",
    "telephone": "phone",
    # Addresses
    "address": "address",
    "street": "address",
    "streetaddress": "address",
    "state": "address",
    "city": "address",
    "zipcode": "address",
    "postalcode": "address",
    "country": "address",
    "building": "address",
    "buildingnumber": "address",
    # Government / tax IDs
    "ssn": "ssn",
    "social security number": "ssn",
    "socialsecuritynumber": "ssn",
    "tax file number": "tax_id",
    "tin": "tax_id",
    "passport": "identifier",
    "passportnumber": "identifier",
    "driver licence": "identifier",
    "driverslicense": "identifier",
    "dln": "identifier",
    # Financial
    "credit card": "account",
    "creditcardnumber": "account",
    "creditcard": "account",
    "bank account": "account",
    "bankaccountnumber": "account",
    "iban": "account",
    "bic": "account",
    "account": "account",
    "routingnumber": "account",
    "bsb": "account",
    # Organizations / employment
    "organization": "organization",
    "company": "organization",
    "companyname": "organization",
    "jobtitle": "identifier",
    "employer": "organization",
    # Identifiers / health
    "medical record": "health_id",
    "medicalrecordnumber": "health_id",
    "health insurance": "health_id",
    "medicare": "health_id",
    "nhs": "health_id",
    "patientid": "health_id",
    # Dates — DOB-specific labels map to the more-specific "date_of_birth"
    # type so the L1 regex precedence rule in _dedupe_detections can protect
    # the specific placeholder ({{DATE_OF_BIRTH_N}}) against the generic
    # "date" label GLiNER may also emit for the same span.
    "date": "date",
    "date of birth": "date_of_birth",
    "dob": "date_of_birth",
    "birthdate": "date_of_birth",
    "birth date": "date_of_birth",
    # Vehicles
    "vehicle": "vehicle",
    "licence plate": "vehicle",
    "licenseplate": "vehicle",
    "vehicleidentificationnumber": "vehicle",
    "vin": "vehicle",
    # IP / web (not routed to swap — consider as identifier)
    "ipv4": "identifier",
    "ipv6": "identifier",
    "ip": "identifier",
    "mac address": "identifier",
    "macaddress": "identifier",
    "url": "identifier",
    # Generic catch-alls
    "id": "identifier",
    "identifier": "identifier",
}


# Labels we request from GLiNER at inference. More labels = more recall
# but slightly more compute. This list covers the ai4privacy taxonomy.
_REQUEST_LABELS: list[str] = [
    "person", "firstname", "lastname", "fullname",
    "email", "phone number", "address", "city", "zipcode",
    "date of birth", "date",
    "social security number", "tax file number", "passport", "driver licence",
    "credit card", "bank account", "iban", "bsb", "routing number",
    "company", "employer", "job title",
    "medical record", "health insurance", "patient id",
    "vehicle identification number", "license plate",
    "identifier",
]


@dataclass(frozen=True)
class GlinerResult:
    reachable: bool
    detections: list[Detection]
    error: str | None = None

    @property
    def count(self) -> int:
        return len(self.detections)


_MODEL_LOCK = Lock()


@lru_cache(maxsize=1)
def _load_model() -> Any | None:
    """Lazy singleton load of the GLiNER model. Returns None on failure."""
    try:
        from gliner import GLiNER  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        logger.warning("gliner import failed: %s", exc)
        return None
    try:
        with _MODEL_LOCK:
            # ``urchade/gliner_multi_pii-v1`` is the published PII-tuned
            # variant. First call downloads ~250MB to ~/.cache/huggingface.
            model = GLiNER.from_pretrained("urchade/gliner_multi_pii-v1")
            logger.info("GLiNER model loaded: urchade/gliner_multi_pii-v1")
            return model
    except Exception as exc:  # noqa: BLE001
        logger.warning("gliner model load failed: %s", exc)
        return None


def detect_with_gliner(text: str) -> GlinerResult:
    """Run GLiNER on ``text`` and return business-typed Detection objects.

    Safe to call without network after first model download — weights
    cache locally. Returns an empty, ``reachable=False`` result on any
    failure so the upstream pipeline keeps working with L1+L2+L3.
    """
    if not text or not text.strip():
        return GlinerResult(reachable=False, detections=[], error="empty_text")

    model = _load_model()
    if model is None:
        return GlinerResult(reachable=False, detections=[], error="model_unavailable")

    # GLiNER has a token limit per call (~384 tokens typical). Chunk long
    # text to keep recall high and avoid truncation surprises. We pick a
    # character-based rough chunk size; overlap handles entities on the
    # boundary. For short inputs this is a no-op.
    CHUNK = 1800
    OVERLAP = 200
    chunks: list[tuple[int, str]] = []
    if len(text) <= CHUNK:
        chunks.append((0, text))
    else:
        pos = 0
        while pos < len(text):
            end = min(len(text), pos + CHUNK)
            chunks.append((pos, text[pos:end]))
            if end == len(text):
                break
            pos = end - OVERLAP

    seen: set[tuple[int, int]] = set()
    detections: list[Detection] = []
    try:
        for chunk_start, chunk in chunks:
            entities = model.predict_entities(chunk, _REQUEST_LABELS, threshold=0.5)
            for ent in entities:
                label = str(ent.get("label", "")).lower().strip()
                business = _LABEL_MAP.get(label)
                if not business:
                    continue
                rel_start = int(ent.get("start", 0))
                rel_end = int(ent.get("end", 0))
                if rel_end <= rel_start:
                    continue
                s = chunk_start + rel_start
                e = chunk_start + rel_end
                if (s, e) in seen:
                    continue
                seen.add((s, e))
                score = float(ent.get("score", 0.9))
                detections.append(Detection(
                    start=s,
                    end=e,
                    entity_type=business,
                    score=min(max(score, 0.5), 0.99),
                    text=text[s:e],
                ))
    except Exception as exc:  # noqa: BLE001
        logger.warning("gliner inference failed: %s", exc)
        return GlinerResult(
            reachable=False, detections=[], error=f"inference:{exc!s}"[:120],
        )

    return GlinerResult(reachable=True, detections=detections)
