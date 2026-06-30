"""Phase 5 — generator counterparts for the L1.5 checksum validators.

Each generator must emit a string that the matching validator accepts
as ``Result.VALID``. Round-trip is the whole game here — no extra
invariants about format spacing or case beyond what the validator
already enforces.

Phase 8 / PC-2 narrowed the generator set to ABN and ACN. TFN and
Medicare are handled by :mod:`entity_generators.mask_surrogate`
because no public authoritative nonissuance proof exists for either
class (see ``G-adr-0007-release-tier-policies.md``).
"""

from __future__ import annotations

from random import Random

from app.services.checksum import (
    Result,
    check_abn,
    check_acn,
    generate_valid_abn,
    generate_valid_acn,
)


def test_generate_valid_abn_passes_validator_200_rolls() -> None:
    rng = Random(0)
    for _ in range(200):
        abn = generate_valid_abn(rng)
        assert len(abn) == 11 and abn.isdigit()
        assert check_abn(abn).result is Result.VALID


def test_generate_valid_acn_passes_validator_200_rolls() -> None:
    rng = Random(0)
    for _ in range(200):
        acn = generate_valid_acn(rng)
        assert len(acn) == 9 and acn.isdigit()
        assert check_acn(acn).result is Result.VALID


def test_generate_valid_abn_is_deterministic_per_rng() -> None:
    a = generate_valid_abn(Random(11))
    b = generate_valid_abn(Random(11))
    assert a == b
