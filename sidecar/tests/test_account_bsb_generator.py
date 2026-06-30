"""Phase 5 — BSB-directory-backed account generator.

Shape produced: ``NNN-NNN NNNNNNNN`` (BSB + space + 8-digit account
number). The BSB half must be a real entry in the committed AusPayNet
directory so the generated account never has to be paired with a
fabricated BSB.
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
from app.services.entity_generators.account_bsb import (
    AccountBsbGenerator,
    try_load,
)
from faker import Faker


def _ctx(seed: int = 42) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_acct",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


def test_try_load_returns_generator_when_directory_present() -> None:
    gen = try_load()
    assert gen is not None
    assert isinstance(gen, AccountBsbGenerator)


def test_generator_output_shape_is_bsb_space_account() -> None:
    gen = try_load()
    assert gen is not None
    out = gen("account", "12345678", _ctx(seed=3))
    bsb, _, acct = out.partition(" ")
    assert len(bsb) == 7 and bsb[3] == "-"
    assert bsb[:3].isdigit() and bsb[4:].isdigit()
    assert acct.isdigit() and len(acct) == 8


def test_generator_bsb_is_in_committed_directory() -> None:
    from app.services.entity_generators.account_bsb import DIRECTORY

    gen = try_load()
    assert gen is not None
    for seed in range(100):
        out = gen("account", "", _ctx(seed=seed))
        bsb = out.split(" ", 1)[0]
        assert bsb in DIRECTORY, f"seed={seed} emitted BSB {bsb!r} not in directory"


def test_generator_is_deterministic_per_rng_seed() -> None:
    gen = try_load()
    assert gen is not None
    a = gen("account", "12345678", _ctx(seed=9))
    b = gen("account", "12345678", _ctx(seed=9))
    assert a == b


def test_generator_varies_across_seeds() -> None:
    gen = try_load()
    assert gen is not None
    outputs = {gen("account", "x", _ctx(seed=s)) for s in range(40)}
    assert len(outputs) > 10


def test_registry_wires_generator_as_account_primary() -> None:
    refresh_registry()
    gen = resolve("account")
    assert isinstance(gen, AccountBsbGenerator)
    registry.pop("account", None)


def test_registry_falls_back_to_legacy_when_directory_missing(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.services.entity_generators.account_bsb as mod

    missing = tmp_path / "definitely-not-here.json"
    monkeypatch.setattr(mod, "DIRECTORY_PATH", missing)

    refresh_registry()
    try:
        gen = resolve("account")
        assert gen is legacy_faker.for_type("account")
    finally:
        registry.pop("account", None)
