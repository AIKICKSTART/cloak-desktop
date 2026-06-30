"""Phase 5 — checksum-enforcing AU identifier generators.

Phase 8 / PC-2 splits these by release policy:
  * ``business_id`` (ABN) and ``acn`` stay checksum-valid — the ABR
    and ASIC are public so a synthetic that passes the public algorithm
    plus a "not-in-register" cross-check can be safely emitted.
  * ``tax_id`` (TFN) and ``health_id`` (Medicare) are downgraded to
    :mod:`mask_surrogate` because there is no public authoritative
    nonissuance proof — emitting a realistic-looking digit string is
    a re-identification risk.

Phase 9 adds the "not-in-register" cross-check via the compiled ABR
index (``sidecar/data/abr_index.sqlite``): a checksum-valid synthetic
that happens to collide with a real ABN/ACN must be re-rolled.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from random import Random

import pytest

from app.services.checksum import (
    Result,
    check_abn,
    check_acn,
    generate_valid_abn,
    generate_valid_acn,
)
from app.services.entity_generators import (
    GeneratorContext,
    refresh_registry,
    registry,
    resolve,
)
from app.services.entity_generators.au_id import (
    ABRRegister,
    AuIdentifierGenerator,
    try_load,
)
from app.services.entity_generators.mask_surrogate import (
    MaskSurrogateGenerator,
)
from faker import Faker


def _ctx(seed: int = 42) -> GeneratorContext:
    return GeneratorContext(
        session_id="doc_id",
        faker=Faker("en_AU"),
        rng=Random(seed),
    )


def test_business_id_output_passes_check_abn() -> None:
    gen = AuIdentifierGenerator()
    for seed in range(50):
        out = gen("business_id", "", _ctx(seed=seed))
        assert check_abn(out).result is Result.VALID, f"bad ABN seed={seed}: {out}"


def test_acn_output_passes_check_acn() -> None:
    gen = AuIdentifierGenerator()
    for seed in range(50):
        out = gen("acn", "", _ctx(seed=seed))
        assert check_acn(out).result is Result.VALID, f"bad ACN seed={seed}: {out}"


def test_au_id_rejects_tax_id_and_health_id_under_pc2() -> None:
    """PC-2 narrows AuIdentifierGenerator to ABN/ACN only — TFN and
    Medicare must route to MaskSurrogateGenerator via the registry, not
    through the checksum path."""
    gen = AuIdentifierGenerator()
    for t in ("tax_id", "health_id"):
        try:
            gen(t, "", _ctx())
        except KeyError:
            continue
        raise AssertionError(
            f"AuIdentifierGenerator should refuse {t!r}; got a result"
        )


def test_au_id_is_deterministic_per_rng() -> None:
    gen = AuIdentifierGenerator()
    a = gen("business_id", "123456782", _ctx(seed=13))
    b = gen("business_id", "123456782", _ctx(seed=13))
    assert a == b


def test_registry_wires_business_id_and_acn_to_checksum_gen() -> None:
    refresh_registry()
    try:
        for t in ("business_id", "acn"):
            gen = resolve(t)
            assert isinstance(gen, AuIdentifierGenerator), (
                f"{t} not wired to checksum gen: got {gen!r}"
            )
    finally:
        for t in ("business_id", "acn"):
            registry.pop(t, None)


def test_registry_wires_tax_id_and_health_id_to_mask_surrogate() -> None:
    refresh_registry()
    try:
        for t in ("tax_id", "health_id"):
            gen = resolve(t)
            assert isinstance(gen, MaskSurrogateGenerator), (
                f"{t} not wired to mask surrogate: got {gen!r}"
            )
    finally:
        for t in ("tax_id", "health_id"):
            registry.pop(t, None)


# --------------------------------------------------------------------------- #
# Phase 9 — PC-2 ABR not-in-register cross-check                              #
# --------------------------------------------------------------------------- #


def _make_abr_fixture(
    path: Path, abns: tuple[str, ...] = (), acns: tuple[str, ...] = ()
) -> None:
    """Build a minimal compiled-ABR-shaped SQLite for tests."""
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE registered_abns (abn TEXT PRIMARY KEY)"
        )
        conn.execute(
            "CREATE TABLE registered_acns (acn TEXT PRIMARY KEY)"
        )
        conn.executemany(
            "INSERT OR IGNORE INTO registered_abns VALUES (?)",
            [(a,) for a in abns],
        )
        conn.executemany(
            "INSERT OR IGNORE INTO registered_acns VALUES (?)",
            [(a,) for a in acns],
        )
        conn.commit()


def test_abr_register_membership_probes(tmp_path: Path) -> None:
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=("11000000948",), acns=("000000019",))
    reg = ABRRegister(db)
    assert reg.contains_abn("11000000948") is True
    assert reg.contains_abn("99999999999") is False
    assert reg.contains_acn("000000019") is True
    assert reg.contains_acn("999999999") is False


def test_business_id_rerolls_when_candidate_is_in_register(
    tmp_path: Path,
) -> None:
    """PC-2: if the first checksum-valid ABN from this rng collides
    with a registered ABN, the generator must re-roll and return a
    different checksum-valid ABN — same deterministic rng state, just
    one more draw past the collision."""
    first_candidate = generate_valid_abn(Random(99))
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=(first_candidate,))
    reg = ABRRegister(db)
    gen = AuIdentifierGenerator(register=reg)
    out = gen("business_id", "", _ctx(seed=99))
    assert out != first_candidate, "generator did not re-roll past the collision"
    assert check_abn(out).result is Result.VALID
    assert reg.contains_abn(out) is False


def test_acn_rerolls_when_candidate_is_in_register(tmp_path: Path) -> None:
    first_candidate = generate_valid_acn(Random(17))
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, acns=(first_candidate,))
    reg = ABRRegister(db)
    gen = AuIdentifierGenerator(register=reg)
    out = gen("acn", "", _ctx(seed=17))
    assert out != first_candidate, "generator did not re-roll past the collision"
    assert check_acn(out).result is Result.VALID
    assert reg.contains_acn(out) is False


def test_generator_stays_deterministic_with_register_attached(
    tmp_path: Path,
) -> None:
    """Same (session, original, rng) must yield the same synthetic even
    when a register is attached — the re-roll loop walks the same path
    both times because the rng is seeded the same. Also pins that the
    re-roll advances the rng (output matches the *second* draw of a
    bare generator), so a future regression that re-seeds inside the
    loop would fail this test."""
    rng_probe = Random(7)
    first_candidate = generate_valid_abn(rng_probe)
    second_candidate = generate_valid_abn(rng_probe)
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=(first_candidate,))
    gen = AuIdentifierGenerator(register=ABRRegister(db))
    out_a = gen("business_id", "", _ctx(seed=7))
    out_b = gen("business_id", "", _ctx(seed=7))
    assert out_a == out_b
    assert out_a == second_candidate, (
        "re-roll did not advance the rng — got first draw again"
    )


def test_business_id_rerolls_past_four_consecutive_collisions(
    tmp_path: Path,
) -> None:
    """Walk the loop most of the way to the cap without exhausting it:
    four collisions in a row must still succeed on the fifth draw.
    Pins that the loop genuinely retries rather than bailing early."""
    probe_rng = Random(321)
    colliders = tuple(generate_valid_abn(probe_rng) for _ in range(4))
    expected_fifth = generate_valid_abn(probe_rng)
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=colliders)
    gen = AuIdentifierGenerator(register=ABRRegister(db))
    out = gen("business_id", "", _ctx(seed=321))
    assert out == expected_fifth
    assert check_abn(out).result is Result.VALID
    assert out not in colliders


def test_acn_generator_raises_when_all_rerolls_collide(
    tmp_path: Path,
) -> None:
    """ACN parallel to the ABN cap-exhaustion test — pins that the
    re-roll loop surfaces the same RuntimeError for the ACN branch
    rather than silently returning a collision."""
    seed_rng = Random(456)
    colliders = tuple(generate_valid_acn(seed_rng) for _ in range(5))
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, acns=colliders)
    gen = AuIdentifierGenerator(register=ABRRegister(db))
    with pytest.raises(RuntimeError, match="re-rolls against ABR register"):
        gen("acn", "", _ctx(seed=456))


def test_generator_raises_when_all_rerolls_collide(
    tmp_path: Path,
) -> None:
    """Cap-exhaustion branch: if every candidate within the re-roll
    budget is in the register, the generator must raise RuntimeError
    rather than silently returning a collision."""
    # Pre-compute the first 5 ABNs a Random(123) rng would produce,
    # then seed the fixture with all of them so every re-roll fails.
    seed_rng = Random(123)
    colliders = tuple(generate_valid_abn(seed_rng) for _ in range(5))
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=colliders)
    gen = AuIdentifierGenerator(register=ABRRegister(db))
    with pytest.raises(RuntimeError, match="re-rolls against ABR register"):
        gen("business_id", "", _ctx(seed=123))


def test_try_load_no_env_var_returns_checksum_only_generator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ABR_INDEX_PATH", raising=False)
    gen = try_load()
    assert isinstance(gen, AuIdentifierGenerator)
    # Checksum-only: producing 50 ABNs should never raise even without
    # a register attached.
    for seed in range(50):
        out = gen("business_id", "", _ctx(seed=seed))
        assert check_abn(out).result is Result.VALID


def test_try_load_missing_file_path_degrades_silently(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    missing = tmp_path / "does_not_exist.sqlite"
    monkeypatch.setenv("ABR_INDEX_PATH", str(missing))
    gen = try_load()
    assert isinstance(gen, AuIdentifierGenerator)
    # Still produces a valid ABN — just without the cross-check.
    out = gen("business_id", "", _ctx(seed=1))
    assert check_abn(out).result is Result.VALID


def test_try_load_missing_file_path_logs_warning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A typo'd ABR_INDEX_PATH degrades gracefully BUT must emit an
    operator-audible warning so nobody thinks they have PC-2 when they
    don't. No env var = deliberate opt-out, no warning."""
    missing = tmp_path / "does_not_exist.sqlite"
    monkeypatch.setenv("ABR_INDEX_PATH", str(missing))
    with caplog.at_level("WARNING", logger="app.services.entity_generators.au_id"):
        try_load()
    assert any(
        "ABR_INDEX_PATH" in rec.message and "file not found" in rec.message
        for rec in caplog.records
    ), f"missing-file warning not emitted; captured: {[r.message for r in caplog.records]}"

    # Unset case: deliberate opt-out, must stay quiet.
    monkeypatch.delenv("ABR_INDEX_PATH", raising=False)
    caplog.clear()
    with caplog.at_level("WARNING", logger="app.services.entity_generators.au_id"):
        try_load()
    assert not caplog.records, "unset env var should not warn"


def test_try_load_present_file_attaches_register(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db)
    monkeypatch.setenv("ABR_INDEX_PATH", str(db))
    gen = try_load()
    assert isinstance(gen, AuIdentifierGenerator)
    assert gen._register is not None
    assert isinstance(gen._register, ABRRegister)


def test_refresh_registry_passes_abr_env_var_through(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When ABR_INDEX_PATH is set to a real file before refresh_registry,
    the registered business_id / acn generator must carry the register."""
    first_candidate = generate_valid_abn(Random(5))
    db = tmp_path / "abr.sqlite"
    _make_abr_fixture(db, abns=(first_candidate,))
    monkeypatch.setenv("ABR_INDEX_PATH", str(db))
    refresh_registry()
    try:
        for t in ("business_id", "acn"):
            gen = resolve(t)
            assert isinstance(gen, AuIdentifierGenerator)
            assert gen._register is not None, f"{t} missing ABR register"
    finally:
        for t in ("business_id", "acn"):
            registry.pop(t, None)
        refresh_registry()
