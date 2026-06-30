"""Pluggable entity-generator registry.

Phase 2 introduces the seam — dataset-backed generators from Phases 3-6
will register themselves here at import time (guarded by data-file
availability). Unregistered types fall through to
:mod:`entity_generators.legacy_faker`, which lifts the original
Faker-based bodies out of :mod:`phi_mapper`.

Generator signature::

    (entity_type: str, original: str, ctx: GeneratorContext) -> str

The controlling dispatcher (``phi_mapper.generate_synthetic``) seeds
both ``ctx.faker`` and ``ctx.rng`` from the same HMAC(session_key,
original) before calling a generator, so deterministic output per
``(session, original)`` is guaranteed regardless of which generator
wins the registry lookup.
"""

from __future__ import annotations

from dataclasses import dataclass
from random import Random
from typing import Protocol

from faker import Faker


@dataclass(frozen=True)
class GeneratorContext:
    session_id: str
    faker: Faker
    rng: Random


class Generator(Protocol):
    def __call__(
        self, entity_type: str, original: str, ctx: GeneratorContext, /
    ) -> str: ...


registry: dict[str, Generator] = {}


def resolve(entity_type: str) -> Generator:
    """Return the best generator for ``entity_type``.

    Registered primaries win; otherwise legacy_faker covers the type.
    Unknown types fall through to legacy_faker's ``identifier`` shape-
    preserver — never ``None`` so dispatchers can call it unguarded.
    """
    from app.services.entity_generators import legacy_faker
    return registry.get(entity_type) or legacy_faker.for_type(entity_type)


_ENV_GUARDED_TYPES = (
    "address",
    "organization",
    "account",
    "tax_id",
    "business_id",
    "health_id",
    "acn",
    "person",
)


def refresh_registry() -> None:
    """Re-evaluate dynamic generator slots.

    Called at module import so normal sidecar startup picks up
    dataset paths from the environment and committed data files.
    Tests also call it after ``monkeypatch.setenv``/``delenv`` or
    after patching data-file paths so the registry reflects the
    current state rather than whatever held at first import.
    """
    for t in _ENV_GUARDED_TYPES:
        registry.pop(t, None)
    from app.services.entity_generators.gnaf_address import try_load as _gnaf
    if (gen := _gnaf()) is not None:
        registry["address"] = gen
    from app.services.entity_generators.org_patterned import try_load as _org
    if (gen := _org()) is not None:
        registry["organization"] = gen
    from app.services.entity_generators.account_bsb import try_load as _acct
    if (gen := _acct()) is not None:
        registry["account"] = gen
    from app.services.entity_generators.au_id import try_load as _au_id
    au_id_gen = _au_id()
    for t in ("business_id", "acn"):
        registry[t] = au_id_gen
    # PC-2: TFN (tax_id) and Medicare (health_id) have no public
    # nonissuance proof — route to the digit-mask surrogate instead
    # of the checksum path.
    from app.services.entity_generators.mask_surrogate import try_load as _mask
    mask_gen = _mask()
    for t in ("tax_id", "health_id"):
        registry[t] = mask_gen
    from app.services.entity_generators.person_au import try_load as _person
    if (gen := _person()) is not None:
        registry["person"] = gen


# Populate env-guarded slots on first import of the package.
refresh_registry()


__all__ = [
    "Generator",
    "GeneratorContext",
    "refresh_registry",
    "registry",
    "resolve",
]
