"""Thin wrapper around :mod:`audit_chain` that never accepts raw PII.

All calls hash the entity value with salted SHA-256 (``SHA256(salt ||
value)``, per-chain random salt — see :func:`audit_chain.chain_salt`)
before persistence so the burn-protocol log only ever contains
irreversible, non-brute-forceable fingerprints. ``user_id`` is fixed to
``"local"`` for the MVP — swap in real auth principals later.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from app.services.audit_chain import FALLBACK_LOG, burn_log, chain_salt
from app.services.audit_crypto import decrypt_line

Severity = Literal["low", "medium", "high"]

# High: regulated tax / health / identity numbers.
# Medium: person-identifying but not regulated (name / email / phone / address).
# Low: business IDs / dates — useful signal but not alone identifying.
_SEVERITY: dict[str, Severity] = {
    "tax_id": "high",
    "health_id": "high",
    "ssn": "high",
    "account": "high",
    "identifier": "high",
    "person": "medium",
    "email": "medium",
    "phone": "medium",
    "address": "medium",
    "organization": "medium",
    "business_id": "low",
    "date": "low",
}


def log_replacement(
    *,
    session_id: str,
    entity_type: str,
    original: str,
    placeholder: str,
    source: str,
) -> None:
    """Record a replacement in the chained burn log.

    ``original`` is immediately hashed (salted — a plain SHA-256 of a
    structured ID like a TFN is reversible by exhaustive search); it is
    never written to disk. ``match_context`` captures the placeholder
    and source only.
    """
    entity_hash = hashlib.sha256(chain_salt() + original.encode("utf-8")).hexdigest()
    burn_log.append(
        session_id=session_id,
        user_id="local",
        entity_type=entity_type,
        entity_hash=entity_hash,
        match_context=f"{placeholder} via {source}",
        severity=_SEVERITY.get(entity_type, "medium"),
    )


def log_chat_event(
    *,
    session_id: str,
    model: str,
    question_chars: int,
) -> None:
    burn_log.append(
        session_id=session_id,
        user_id="local",
        entity_type="chat",
        entity_hash="",  # no entity — just a session event
        match_context=f"chat via {model} (q={question_chars} chars)",
        severity="low",
    )


def log_extraction(
    *,
    session_id: str,
    document_id: str,
    segment_count: int,
    form_field_count: int,
) -> None:
    """Record that a document was extracted. No document text touches the log."""
    burn_log.append(
        session_id=session_id,
        user_id="local",
        entity_type="extraction",
        entity_hash="",
        match_context=(
            f"extract doc={document_id[:12]} "
            f"segments={segment_count} fields={form_field_count}"
        ),
        severity="low",
    )


def log_trust_boundary_violation(
    *,
    session_id: str,
    entity_types: list[str],
    count: int,
) -> None:
    """Record that an outbound prompt was blocked because raw PII was detected.

    Only entity *types* (``tax_id``, ``health_id``, etc.) and a count are
    recorded — never the offending values. TRUST-01 emits this event.
    """
    # Sort + de-dupe types for stable serialisation — the chain hash must
    # be reproducible across processes with the same detection outcome.
    types_key = ",".join(sorted(set(entity_types)))
    burn_log.append(
        session_id=session_id,
        user_id="local",
        entity_type="trust_boundary_violation",
        entity_hash="",
        match_context=f"blocked types=[{types_key}] count={count}",
        severity="high",
    )


def read_session_events(session_id: str) -> list[dict[str, object]]:
    """Return every burn-log event for ``session_id``, oldest first."""
    path: Path = FALLBACK_LOG
    if not path.exists():
        return []
    out: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            plaintext = decrypt_line(line)
            if not plaintext:
                continue
            try:
                rec = json.loads(plaintext)
            except json.JSONDecodeError:
                continue
            if rec.get("session_id") == session_id:
                out.append(rec)
    return out
