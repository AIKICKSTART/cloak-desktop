"""Phase 3 — G-NAF address generator.

Pins the contract for the dataset-backed address generator that
replaces ``legacy_faker._address`` when ``GNAF_INDEX_PATH`` points at
a pre-built SQLite index. The real index is built from Geoscape
G-NAF CSV (operator-only; not committable) by
``sidecar/scripts/build_gnaf_index.py``; these tests construct a
tiny fixture inline so CI can cover the code path without the
licenced dataset.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from random import Random

import pytest

from app.services.entity_generators import (
    GeneratorContext,
    refresh_registry,
    registry,
    resolve,
)
from app.services.entity_generators import legacy_faker
from app.services.entity_generators.gnaf_address import (
    GnafAddressGenerator,
)
from faker import Faker


def _build_fixture_index(path: Path) -> None:
    """Write a 3-street, 3-suburb SQLite fixture matching the prod schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE street_names (
                name TEXT NOT NULL,
                street_types TEXT NOT NULL  -- JSON array
            );
            CREATE TABLE suburb_postcode (
                suburb TEXT NOT NULL,
                state TEXT NOT NULL,
                postcode TEXT NOT NULL
            );
            """
        )
        conn.executemany(
            "INSERT INTO street_names(name, street_types) VALUES (?, ?)",
            [
                ("Kingsford", json.dumps(["Street", "Road"])),
                ("Brightwater", json.dumps(["Avenue", "Drive"])),
                ("Peterson", json.dumps(["Lane"])),
            ],
        )
        conn.executemany(
            "INSERT INTO suburb_postcode(suburb, state, postcode) VALUES (?, ?, ?)",
            [
                ("Sydney", "NSW", "2000"),
                ("Melbourne", "VIC", "3000"),
                ("Brisbane", "QLD", "4000"),
            ],
        )


def _ctx(session_id: str = "doc_x", seed: int = 42) -> GeneratorContext:
    return GeneratorContext(
        session_id=session_id,
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


# ---------------------------------------------------------------------------
# Generator contract
# ---------------------------------------------------------------------------


def test_generator_produces_non_empty_address(tmp_path: Path) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    out = gen("address", "10 Downing Street, London", _ctx())
    assert out
    assert isinstance(out, str)


def test_generator_is_deterministic_per_rng_seed(tmp_path: Path) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    a = gen("address", "irrelevant", _ctx(seed=123))
    b = gen("address", "irrelevant", _ctx(seed=123))
    assert a == b


def test_generator_varies_across_rng_seeds(tmp_path: Path) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    seen = {gen("address", "x", _ctx(seed=s)) for s in range(20)}
    # With 3 streets × 3 street types × 3 suburbs × ~999 house numbers
    # × optional unit, 20 seeds should produce multiple unique strings.
    assert len(seen) > 1


def test_generator_never_returns_the_original_for_fixture_inputs(
    tmp_path: Path,
) -> None:
    """Determinism across 50 seeds with common AU-shaped originals —
    the generator must not accidentally regurgitate any of them."""
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    originals = [
        "1 Kingsford Street, Sydney NSW 2000",
        "22 Brightwater Avenue, Melbourne VIC 3000",
        "3 Peterson Lane, Brisbane QLD 4000",
    ]
    for orig in originals:
        for seed in range(50):
            out = gen("address", orig, _ctx(seed=seed))
            assert out != orig, f"seed={seed} leaked original {orig!r}"


def test_suburb_state_postcode_is_a_real_triple_not_a_cross_join(
    tmp_path: Path,
) -> None:
    """Sydney NSW 2000 is valid; Sydney VIC 3000 is not. The generator
    must sample a whole (suburb, state, postcode) row together."""
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    valid_triples = {("Sydney", "NSW", "2000"),
                     ("Melbourne", "VIC", "3000"),
                     ("Brisbane", "QLD", "4000")}
    # Output tail looks like "..., <suburb> <state> <postcode>".
    tail_re = re.compile(r",\s*([A-Za-z ]+?)\s+([A-Z]{2,3})\s+(\d{4})\s*$")
    for seed in range(100):
        out = gen("address", "", _ctx(seed=seed))
        m = tail_re.search(out)
        assert m, f"output {out!r} did not match AU address tail"
        assert (m.group(1), m.group(2), m.group(3)) in valid_triples, (
            f"seed={seed} emitted invalid triple {m.groups()!r} in {out!r}"
        )


def test_generator_output_has_street_prefix_and_street_type(
    tmp_path: Path,
) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    gen = GnafAddressGenerator(db)
    # Structure: optional "N/" unit, house number, street name, street
    # type, comma, suburb state postcode.
    full_re = re.compile(
        r"^(?:\d+/)?\d+\s+\w[\w ]*?\s+"
        r"(Street|Road|Avenue|Drive|Lane|Crescent|Court|Place|Parade),"
        r"\s+[A-Za-z ]+\s+[A-Z]{2,3}\s+\d{4}$"
    )
    for seed in range(30):
        out = gen("address", "", _ctx(seed=seed))
        assert full_re.match(out), f"seed={seed} bad shape: {out!r}"


# ---------------------------------------------------------------------------
# Env-var auto-registration
# ---------------------------------------------------------------------------


def test_registry_registers_gnaf_when_env_var_points_at_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    monkeypatch.setenv("GNAF_INDEX_PATH", str(db))

    refresh_registry()
    try:
        gen = resolve("address")
        assert isinstance(gen, GnafAddressGenerator)
    finally:
        registry.pop("address", None)


def test_registry_falls_back_to_legacy_when_env_var_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GNAF_INDEX_PATH", raising=False)

    refresh_registry()
    gen = resolve("address")
    assert gen is legacy_faker.for_type("address")


def test_registry_falls_back_to_legacy_when_env_var_points_at_missing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "GNAF_INDEX_PATH", str(tmp_path / "does-not-exist.sqlite")
    )

    refresh_registry()
    gen = resolve("address")
    assert gen is legacy_faker.for_type("address")


# ---------------------------------------------------------------------------
# Phase 8 / PC-1 — synthetic street lexeme policy
#
# Real locality triple (suburb+state+postcode) stays. Street name must NOT
# be drawn from the G-NAF street_names index, because a composed address
# that re-uses a real street in a real locality would coincidentally
# resolve to a real dwelling.
# ---------------------------------------------------------------------------


def test_street_name_is_not_drawn_from_gnaf_street_index(
    tmp_path: Path,
) -> None:
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    real_streets = {"Kingsford", "Brightwater", "Peterson"}
    gen = GnafAddressGenerator(db)
    street_re = re.compile(
        r"^(?:\d+/)?\d+\s+([^ ]+)\s+"
        r"(?:Street|Road|Avenue|Drive|Lane|Crescent|Court|Place|Parade),"
    )
    for seed in range(200):
        out = gen("address", "irrelevant", _ctx(seed=seed))
        m = street_re.match(out)
        assert m, f"seed={seed} bad shape: {out!r}"
        stem = m.group(1)
        assert stem not in real_streets, (
            f"seed={seed} leaked real G-NAF street {stem!r} in {out!r}"
        )


def test_locality_triple_remains_real_under_new_policy(
    tmp_path: Path,
) -> None:
    """PC-1 changes street sourcing, not locality sourcing — real triples
    (suburb, state, postcode) must still come from the G-NAF index."""
    db = tmp_path / "gnaf.sqlite"
    _build_fixture_index(db)
    valid_triples = {
        ("Sydney", "NSW", "2000"),
        ("Melbourne", "VIC", "3000"),
        ("Brisbane", "QLD", "4000"),
    }
    gen = GnafAddressGenerator(db)
    tail_re = re.compile(r",\s*([A-Za-z ]+?)\s+([A-Z]{2,3})\s+(\d{4})\s*$")
    for seed in range(100):
        out = gen("address", "", _ctx(seed=seed))
        m = tail_re.search(out)
        assert m, f"seed={seed} bad tail: {out!r}"
        assert (m.group(1), m.group(2), m.group(3)) in valid_triples
