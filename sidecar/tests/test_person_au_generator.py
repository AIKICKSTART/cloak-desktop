"""Phase 6 — AEC/ABS-frequencies person generator.

Composes synthetic AU personal names by mechanical recombination:
  * given name drawn from AEC public-rolls aggregate frequency
  * surname drawn from ABS-aligned curated frequency

Never samples a real AEC roll. Only aggregated frequencies are
committed; recombination is what produces the twin.
"""

from __future__ import annotations

from random import Random

import pytest

from app.services.entity_generators import (
    GeneratorContext,
    refresh_registry,
    registry,
    resolve,
)
from app.services.entity_generators import legacy_faker
from app.services.entity_generators.person_au import (
    PersonAuGenerator,
    try_load,
)
from faker import Faker


def _ctx(seed: int = 42) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_person",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


def test_try_load_returns_generator_when_data_files_are_present() -> None:
    gen = try_load()
    assert gen is not None
    assert isinstance(gen, PersonAuGenerator)


def test_generator_output_is_two_words_firstname_surname() -> None:
    gen = PersonAuGenerator()
    for seed in range(50):
        out = gen("person", "John Smith", _ctx(seed=seed))
        parts = out.split()
        assert len(parts) == 2, f"seed={seed} produced {out!r}"
        assert parts[0].isalpha() and parts[1].isalpha()


def test_generator_is_deterministic_per_rng_seed() -> None:
    gen = PersonAuGenerator()
    a = gen("person", "John Smith", _ctx(seed=11))
    b = gen("person", "John Smith", _ctx(seed=11))
    assert a == b


def test_generator_varies_across_seeds() -> None:
    gen = PersonAuGenerator()
    outputs = {gen("person", "x", _ctx(seed=s)) for s in range(50)}
    # With ~100 given × ~100 surname and weighted draws, 50 seeds
    # should produce at least 20 unique pairings.
    assert len(outputs) > 20


def test_generator_preserves_all_caps_original_case() -> None:
    gen = PersonAuGenerator()
    out = gen("person", "JOHN SMITH", _ctx(seed=3))
    assert out == out.upper(), f"expected upper, got {out!r}"


def test_generator_keeps_mixed_case_as_title_case() -> None:
    gen = PersonAuGenerator()
    out = gen("person", "John Smith", _ctx(seed=3))
    assert out != out.upper()
    # Firstname + surname, both starting with a capital letter.
    first, last = out.split()
    assert first[0].isupper() and last[0].isupper()


def test_generator_never_matches_original_for_common_names() -> None:
    """Over 50 seeds with the same common original, the generator
    should essentially never echo it back. The collision gate in
    phi_mapper is a further guard, but at the generator level the
    re-use rate must already be low."""
    gen = PersonAuGenerator()
    echoes = sum(
        1 for seed in range(50)
        if gen("person", "John Smith", _ctx(seed=seed)) == "John Smith"
    )
    assert echoes == 0, f"{echoes} seeds echoed 'John Smith'"


def test_registry_wires_generator_as_person_primary() -> None:
    refresh_registry()
    gen = resolve("person")
    assert isinstance(gen, PersonAuGenerator)
    registry.pop("person", None)


def test_registry_falls_back_to_legacy_when_data_files_missing(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If either frequency file is missing, the person slot must fall
    through to legacy_faker.for_type('person')."""
    import app.services.entity_generators.person_au as mod

    missing = tmp_path / "definitely-not-here.json"
    monkeypatch.setattr(mod, "GIVEN_NAMES_PATH", missing)

    refresh_registry()
    try:
        gen = resolve("person")
        assert gen is legacy_faker.for_type("person")
    finally:
        registry.pop("person", None)
