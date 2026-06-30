"""Deterministic synthesis of synthetic replacements for placeholders.

Adapted from CLOAK's ``src/ise/phi_mapper.py`` (HMAC-seeded Faker technique),
rewritten self-contained for the Adobe demo:

  * No Redis / Fernet — the phi-table lives on the :class:`Session` dataclass.
  * No CLOAK-specific imports.
  * Adds type-dispatched Faker generators for every entity type in our
    :mod:`detector` ``_TYPE_MAP`` plus the regional ID types from
    :mod:`regex_layer` (``tax_id`` / ``business_id`` / ``health_id`` / ...).

Properties preserved from the original:

  * Deterministic per session — same original value in the same session
    always maps to the same synthetic value (HMAC(session_key, original)).
  * Session-scoped — different sessions map the same original to different
    synthetics (prevents cross-session correlation).
  * Format-preserving — generated values look like the entity type
    (phone numbers look like phone numbers, emails look like emails).
  * Offline — no network call required.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import random
import re
from functools import lru_cache

from faker import Faker

from app.services.collision_checker import (
    MAX_RETRIES,
    CollisionRetriesExhausted,
    unique_for_session,
)
from app.services.entity_generators import GeneratorContext, resolve
from app.session import Replacement, Session

logger = logging.getLogger(__name__)


def _session_key(session_id: str) -> bytes:
    """Derive a 32-byte key from a master env key + session id."""
    master = (
        os.getenv("SECURITY_VAULT_MASTER_KEY")
        or os.getenv("VAULT_MASTER_KEY")
        or "demo-ephemeral-key-change-me-in-prod"
    ).encode()
    return hashlib.sha256(master + b":" + session_id.encode()).digest()[:32]


def _seed_from(key: bytes, value: str) -> int:
    mac = hmac.new(key, value.encode("utf-8"), "sha256").digest()
    # 31-bit positive int — Faker.seed accepts any int.
    return int.from_bytes(mac[:4], "big") & 0x7FFFFFFF


@lru_cache(maxsize=1)
def _faker() -> Faker:
    return Faker("en_AU")  # Australian locale matches our demo PDFs; swap later.


def generate_synthetic(
    entity_type: str,
    original: str,
    *,
    session_id: str,
    session: Session | None = None,
) -> str:
    """Return a deterministic synthetic value for ``original`` within ``session_id``.

    Same ``(session_id, original)`` pair always returns the same synthetic; a
    different session yields a different synthetic. Format is preserved per
    entity type.

    When ``session`` is supplied, the output is additionally routed through
    :func:`collision_checker.unique_for_session` — a candidate equal to the
    original, or equal to a twin already assigned in the session, is rejected
    and the generator is re-rolled with a bumped salt. After :data:`MAX_RETRIES`
    unsuccessful attempts, :class:`CollisionRetriesExhausted` is raised.
    """
    key = _session_key(session_id)
    gen = resolve(entity_type)
    for attempt in range(MAX_RETRIES):
        # attempt 0 keeps the pre-Phase-2 seed so the default (no-session)
        # call path still returns byte-for-byte identical output.
        salt = (
            f"{entity_type}:{original}"
            if attempt == 0
            else f"{entity_type}:{original}:retry{attempt}"
        )
        seed = _seed_from(key, salt)
        Faker.seed(seed)
        ctx = GeneratorContext(
            session_id=session_id,
            faker=_faker(),
            rng=random.Random(seed),
        )
        candidate = gen(entity_type, original, ctx)
        if session is None or unique_for_session(candidate, original, session):
            return candidate
    raise CollisionRetriesExhausted(
        f"{entity_type!r} for {original!r} exhausted {MAX_RETRIES} retries"
    )


def phi_map_session(session: Session) -> dict[str, str]:
    """Populate ``session.placeholder_to_synthetic`` and ``session.synthesized_text``.

    Returns the ``placeholder → synthetic`` mapping. Incremental: if any
    new replacements have been added since the last call (e.g. from an
    extra L3 run, a manual mark, or a follow-up upload), generate
    synthetics for those too. Existing twins are preserved deterministically.
    """
    mapping = dict(session.placeholder_to_synthetic)
    changed = False
    # Rebind session.placeholder_to_synthetic to the in-progress mapping so
    # collision_checker.unique_for_session sees each new twin we add as we
    # go — otherwise two originals processed in the same call could both
    # settle on the same synthetic.
    session.placeholder_to_synthetic = mapping
    for rep in session.replacements:
        if rep.placeholder in mapping:
            continue
        try:
            mapping[rep.placeholder] = generate_synthetic(
                rep.entity_type, rep.original,
                session_id=session.document_id, session=session,
            )
        except CollisionRetriesExhausted as exc:
            # Trust boundary is unaffected: the placeholder still hides the
            # original from any downstream consumer. Skip the synthetic for
            # this one record rather than failing the whole rebuild — the
            # synthesized view will show {{TYPE_N}} for it instead of a twin.
            logger.warning("phi_map_session skipping synth for %s: %s", rep.placeholder, exc)
            continue
        changed = True

    if changed or not session.synthesized_text:
        session.placeholder_to_synthetic = mapping
        session.synthesized_text = _substitute(session.transformed_text, mapping)
    return mapping


_PLACEHOLDER_PATTERN = re.compile(r"\{\{[A-Z_]+_\d+\}\}")


def _substitute(text: str, mapping: dict[str, str]) -> str:
    def repl(m: re.Match[str]) -> str:
        return mapping.get(m.group(0), m.group(0))

    return _PLACEHOLDER_PATTERN.sub(repl, text)


def reverse_lookup(session: Session) -> dict[str, str]:
    """``synthetic → original`` map, for in-answer restoration.

    Dash-fold the synthetic keys so the stream-side substring scan
    matches against whatever dash char the model emitted. The Restorer
    also folds the buffer, so this is defense-in-depth — if a caller
    bypasses the Restorer, their keys are still normalised.
    """
    from app.services.restorer import _fold_dashes  # avoid circular import at module load
    forward = session.placeholder_to_synthetic
    out: dict[str, str] = {}
    for rep in session.replacements:
        synth = forward.get(rep.placeholder)
        if synth:
            out[_fold_dashes(synth)] = rep.original
    return out


# Hand-off ``Replacement`` values are fine — Faker & hmac use strings; no
# network, no external state. Safe to unit-test inline.
__all__ = [
    "Replacement",
    "generate_synthetic",
    "phi_map_session",
    "reverse_lookup",
]
