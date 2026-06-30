"""Phase 4 — ASIC-patterned organisation generator.

Pins the contract for the deterministic org-name generator that
composes curated AU-flavour stems with a statistical suffix
distribution drawn from ASIC's public summary. No real company name
is ever emitted — all outputs are mechanical recombinations.

The GO gate from the stateful-roaming-pillow plan ("zero accidental
collision with any real ASIC-registered company, spot-checked against
ABN lookup") is an operator / manual step; here we only pin the
code-level invariants.
"""

from __future__ import annotations

from collections import Counter
from random import Random

import pytest

from app.services.entity_generators import (
    GeneratorContext,
    refresh_registry,
    registry,
    resolve,
)
from app.services.entity_generators import legacy_faker
from app.services.entity_generators.org_patterned import (
    OrgPatternedGenerator,
    try_load,
)
from faker import Faker


def _ctx(seed: int = 42) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_org",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


def test_try_load_returns_generator_when_data_files_are_present() -> None:
    gen = try_load()
    assert gen is not None
    assert isinstance(gen, OrgPatternedGenerator)


def test_generator_is_deterministic_per_rng_seed() -> None:
    gen = OrgPatternedGenerator()
    a = gen("organization", "Acme Pty Ltd", _ctx(seed=7))
    b = gen("organization", "Acme Pty Ltd", _ctx(seed=7))
    assert a == b


def test_generator_varies_across_rng_seeds() -> None:
    gen = OrgPatternedGenerator()
    outputs = {gen("organization", "x", _ctx(seed=s)) for s in range(30)}
    assert len(outputs) > 5


def test_generator_output_word_count_is_two_to_six() -> None:
    gen = OrgPatternedGenerator()
    for seed in range(100):
        out = gen("organization", "irrelevant", _ctx(seed=seed))
        n = len(out.split())
        assert 2 <= n <= 6, f"seed={seed} produced {n}-word output {out!r}"


def test_generator_preserves_all_caps_original_case() -> None:
    gen = OrgPatternedGenerator()
    out = gen("organization", "ACME HOLDINGS PTY LTD", _ctx(seed=3))
    assert out == out.upper(), f"expected upper, got {out!r}"


def test_generator_leaves_mixed_case_original_in_title_case() -> None:
    gen = OrgPatternedGenerator()
    out = gen("organization", "Acme Holdings Pty Ltd", _ctx(seed=3))
    assert out != out.upper()
    # Every word begins with an upper-case letter (title-ish).
    assert all(
        w[0].isupper() for w in out.split()
        if w and w[0].isalpha()
    )


def test_suffix_distribution_is_weighted_pty_ltd_dominant() -> None:
    """Over 2000 calls the Pty Ltd suffix should dominate, and all
    emitted suffixes must come from the curated distribution."""
    gen = OrgPatternedGenerator()
    from app.services.entity_generators.org_patterned import SUFFIX_WEIGHTS

    counts: Counter[str] = Counter()
    for seed in range(2000):
        out = gen("organization", "", _ctx(seed=seed))
        matched = next(
            (suf for suf in SUFFIX_WEIGHTS if out.endswith(suf)),
            None,
        )
        assert matched is not None, f"seed={seed} emitted unknown suffix: {out!r}"
        counts[matched] += 1

    pty_ltd_share = (counts["Pty Ltd"] + counts["Pty Limited"]) / 2000
    assert pty_ltd_share > 0.55, (
        f"Pty Ltd / Pty Limited share too low ({pty_ltd_share:.2%}) — "
        "distribution weighting is not being applied"
    )


def test_stems_do_not_include_famous_au_companies() -> None:
    """Belt-and-braces for the GO gate: no stem should match a well-
    known ASIC-registered company by bare name."""
    from app.services.entity_generators.org_patterned import STEMS

    famous = {
        "Coles", "Woolworths", "BHP", "Rio Tinto", "Telstra",
        "Optus", "Qantas", "CBA", "Commonwealth", "Westpac",
        "ANZ", "NAB", "Macquarie", "Wesfarmers", "Bunnings",
    }
    collisions = {s for s in STEMS if s in famous}
    assert not collisions, f"famous-name collisions in stems: {collisions}"


def test_registry_wires_generator_as_organization_primary() -> None:
    refresh_registry()
    gen = resolve("organization")
    assert isinstance(gen, OrgPatternedGenerator)
    # Clean up so other tests see a pristine registry.
    registry.pop("organization", None)


def test_registry_falls_back_to_legacy_when_data_files_missing(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the curated JSON disappears (e.g. deployment forgot to
    include sidecar/data/), the org generator must fall back to
    legacy_faker rather than crashing at resolve time."""
    import app.services.entity_generators.org_patterned as mod

    missing = tmp_path / "definitely-not-here.json"
    monkeypatch.setattr(mod, "STEMS_PATH", missing)

    refresh_registry()
    try:
        gen = resolve("organization")
        assert gen is legacy_faker.for_type("organization")
    finally:
        registry.pop("organization", None)
