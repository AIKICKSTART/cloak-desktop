"""Phase 8 / PC-2 — mask surrogate for TFN and Medicare.

Neither identifier class has a public authoritative nonissuance proof,
so a checksum-valid twin is a re-identification risk: an attacker can
treat any returned string as a candidate real TFN / Medicare number.

The masked surrogate preserves the original *shape* (group pattern)
so the replaced document still reads naturally, but replaces every
digit with ``X``. Same ``(session, original)`` seed produces the same
output — determinism is upheld even though the output no longer
depends on the rng (the mask is a function of shape only).
"""

from __future__ import annotations

from random import Random

from app.services.entity_generators import GeneratorContext
from app.services.entity_generators.mask_surrogate import (
    MaskSurrogateGenerator,
)
from faker import Faker


def _ctx(seed: int = 0) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_id",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


def test_tfn_3_3_3_shape_is_masked_to_xxx_xxx_xxx() -> None:
    gen = MaskSurrogateGenerator()
    out = gen("tax_id", "123 456 782", _ctx())
    assert out == "XXX XXX XXX"


def test_tfn_run_together_9_digits_is_masked_run_together() -> None:
    gen = MaskSurrogateGenerator()
    out = gen("tax_id", "123456782", _ctx())
    assert out == "XXXXXXXXX"


def test_medicare_4_5_1_shape_is_masked_to_xxxx_xxxxx_x() -> None:
    gen = MaskSurrogateGenerator()
    out = gen("health_id", "2428 77813 1", _ctx())
    assert out == "XXXX XXXXX X"


def test_medicare_without_issue_number_uses_10_digit_mask() -> None:
    gen = MaskSurrogateGenerator()
    out = gen("health_id", "2428 77813", _ctx())
    assert out == "XXXX XXXXX"


def test_mask_leaves_non_digit_separators_in_place() -> None:
    """Hyphens, slashes, parens in the original shape carry through —
    only digits are obscured. This keeps the document readable."""
    gen = MaskSurrogateGenerator()
    out = gen("tax_id", "123-456-782", _ctx())
    assert out == "XXX-XXX-XXX"


def test_mask_is_deterministic() -> None:
    """Same original → same mask, independent of rng seed."""
    gen = MaskSurrogateGenerator()
    a = gen("tax_id", "123 456 782", _ctx(seed=1))
    b = gen("tax_id", "123 456 782", _ctx(seed=999))
    assert a == b


def test_mask_contains_no_digits() -> None:
    """The core invariant: a masked surrogate never contains a digit,
    so no downstream consumer can treat it as a candidate real TFN."""
    gen = MaskSurrogateGenerator()
    for original in (
        "123 456 782",
        "123456782",
        "2428 77813 1",
        "999-999-999",
    ):
        out = gen("tax_id", original, _ctx())
        assert not any(c.isdigit() for c in out), (
            f"mask leaked digit for {original!r}: {out!r}"
        )
