"""Phase 8 / PC-2 — phone generation lands in ACMA drama range only.

ACMA allocates ``0491 570 000`` through ``0491 570 999`` as the
reserved drama/fiction mobile range — films, TV scripts and testing
use these numbers because they are permanently unallocated to real
customers. The research prescribes this range for synthetic mobile
twins so our output cannot ring a real person.

For AU landlines we keep the ``5550`` convention (widely recognised
as dummy) as a shape-preserving fallback; the exact area-code digit
is preserved from the original so ``02 9000 1111`` stays a Sydney-
shaped synthetic.
"""

from __future__ import annotations

import re
from random import Random

from app.services.entity_generators import GeneratorContext
from app.services.entity_generators.legacy_faker import _phone
from faker import Faker


def _ctx(seed: int = 0) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_id",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


_MOBILE_DRAMA_RE = re.compile(r"(?:\+61\s*491|0491)\s*570\s*\d{3}")


def test_au_mobile_domestic_goes_to_drama_range() -> None:
    for seed in range(50):
        out = _phone("phone", "0412 345 678", _ctx(seed=seed))
        assert _MOBILE_DRAMA_RE.search(out), (
            f"seed={seed} not in 0491 570 range: {out!r}"
        )


def test_au_mobile_e164_goes_to_drama_range() -> None:
    for seed in range(50):
        out = _phone("phone", "+61 412 345 678", _ctx(seed=seed))
        assert _MOBILE_DRAMA_RE.search(out), (
            f"seed={seed} not in 0491 570 range: {out!r}"
        )


def test_drama_range_last_three_digits_vary_across_seeds() -> None:
    seen = {
        _phone("phone", "0412 345 678", _ctx(seed=s))
        for s in range(50)
    }
    assert len(seen) > 5, f"drama range is not varying: {seen!r}"


def test_landline_preserves_area_code_digit_and_uses_5550() -> None:
    """02 → Sydney landline synthetic stays 02-shaped."""
    out = _phone("phone", "02 9000 1234", _ctx())
    assert out.startswith("02 5550"), f"landline not 02 5550-shaped: {out!r}"


def test_phone_never_emits_real_looking_04_non_drama_mobile() -> None:
    """Even with varied originals, output must always be in 0491 570
    range or 5550 range — never a plausible real mobile like
    ``0412 ...`` or ``0430 ...``."""
    originals = ["0412 345 678", "+61 430 111 222", "0499 888 777"]
    forbidden = re.compile(r"\b04(?!91\s*570\b)\d{2}\b")
    for orig in originals:
        for seed in range(20):
            out = _phone("phone", orig, _ctx(seed=seed))
            assert not forbidden.search(out), (
                f"leaked non-drama mobile prefix: {out!r} (original={orig!r})"
            )
