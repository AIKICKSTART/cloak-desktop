import json
from pathlib import Path

import pytest

from app.services.audit_chain import _GENESIS_HASH, BurnProtocolLog, _compute_chain_hash


def _new_log_at(tmp_path: Path) -> tuple[BurnProtocolLog, Path]:
    """Return a fresh BurnProtocolLog pointed at an isolated JSONL file."""
    import app.services.audit_chain as ac

    log_file = tmp_path / "burn.jsonl"
    # The module writes to ``FALLBACK_LOG`` — redirect for this test.
    ac.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    return BurnProtocolLog(), log_file


def test_append_writes_chained_record(tmp_path: Path) -> None:
    log, path = _new_log_at(tmp_path)
    event_id = log.append(
        session_id="s1",
        user_id="u1",
        entity_type="person",
        entity_hash="deadbeef",
        match_context="{{PERSON_1}} via rule",
        severity="medium",
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["event_id"] == event_id
    assert record["chain_hash"]
    assert record["session_id"] == "s1"


def test_verify_chain_detects_tamper(tmp_path: Path) -> None:
    log, path = _new_log_at(tmp_path)
    for i in range(3):
        log.append(
            session_id="s1",
            user_id="u1",
            entity_type="person",
            entity_hash=f"hash_{i}",
            match_context=f"ctx_{i}",
            severity="low",
        )

    valid, n, msg = BurnProtocolLog.verify_chain(path)
    assert valid is True
    assert n == 3
    assert msg == ""

    # Tamper with the middle record.
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["match_context"] = "TAMPERED"
    lines[1] = json.dumps(tampered)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    valid, _, msg = BurnProtocolLog.verify_chain(path)
    assert valid is False
    assert "Chain broken" in msg


def test_verify_chain_ignores_blank_lines(tmp_path: Path) -> None:
    log, path = _new_log_at(tmp_path)
    log.append(
        session_id="s1",
        user_id="u1",
        entity_type="person",
        entity_hash="h",
        match_context="c",
        severity="low",
    )
    path.write_text(path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
    valid, _, _ = BurnProtocolLog.verify_chain(path)
    assert valid is True


def test_verify_chain_returns_true_for_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "nope.jsonl"
    valid, n, msg = BurnProtocolLog.verify_chain(missing)
    assert valid is True
    assert n == 0


def test_verify_chain_flags_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "b.jsonl"
    path.write_text("{not json}\n", encoding="utf-8")
    valid, _, msg = BurnProtocolLog.verify_chain(path)
    assert valid is False
    assert "Invalid JSON" in msg


def test_compute_chain_hash_is_deterministic() -> None:
    payload = {"a": 1, "b": "x"}
    h1 = _compute_chain_hash(_GENESIS_HASH, payload)
    h2 = _compute_chain_hash(_GENESIS_HASH, payload)
    assert h1 == h2
    # Sensitive to payload change.
    assert _compute_chain_hash(_GENESIS_HASH, {"a": 2, "b": "x"}) != h1


def test_genesis_hash_is_thirty_two_zero_bytes() -> None:
    """AUDIT-01 plan spec pins the genesis state. 64 hex chars = 32 bytes,
    all zero — future implementations reading the chain must seed to this
    exact constant or verification will fail for all legacy logs.
    """
    assert _GENESIS_HASH == "00" * 32
    assert len(_GENESIS_HASH) == 64


def test_key_reordering_does_not_change_hash() -> None:
    """JCS determinism: the Python dict happens to be insertion-ordered in
    CPython, but audit serialisation must be order-independent so that a
    producer rebuilding the same payload in a different order still
    reproduces the hash (AC 1).
    """
    a = {"a": 1, "b": 2, "c": 3}
    b = {"c": 3, "a": 1, "b": 2}
    assert _compute_chain_hash(_GENESIS_HASH, a) == _compute_chain_hash(_GENESIS_HASH, b)


def test_default_log_path_is_package_anchored_not_cwd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S21/S27: the burn log must never resolve relative to the CWD —
    running the sidecar from the repo root used to drop
    ``data/burn_protocol.jsonl`` into the working tree.
    """
    import app.services.audit_chain as ac

    monkeypatch.delenv("CLOAK_AUDIT_LOG", raising=False)
    path = ac._default_log_path()
    assert path.is_absolute()
    sidecar_root = Path(ac.__file__).resolve().parent.parent.parent
    assert path == sidecar_root / "var" / "burn_protocol.jsonl"


def test_default_log_path_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import app.services.audit_chain as ac

    target = tmp_path / "appdata" / "burn_protocol.jsonl"
    monkeypatch.setenv("CLOAK_AUDIT_LOG", str(target))
    assert ac._default_log_path() == target


def test_append_creates_nested_log_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The app-data default nests the log under ``data/`` — parents must
    be created on first write."""
    import app.services.audit_chain as ac

    log_file = tmp_path / "data" / "nested" / "burn.jsonl"
    monkeypatch.setattr(ac, "FALLBACK_LOG", log_file)
    BurnProtocolLog().append(
        session_id="s1",
        user_id="u1",
        entity_type="person",
        entity_hash="h",
        match_context="c",
        severity="low",
    )
    assert log_file.exists()


def test_chain_salt_minted_once_and_stable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """S22: the per-chain salt is random, persisted next to the log, and
    stable across calls and chain instances."""
    import app.services.audit_chain as ac

    monkeypatch.setattr(ac, "FALLBACK_LOG", tmp_path / "burn.jsonl")
    salt = ac.chain_salt()
    assert len(salt) == 32
    assert (tmp_path / "burn.salt").exists()
    assert ac.chain_salt() == salt


def test_chain_salt_differs_per_chain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import app.services.audit_chain as ac

    monkeypatch.setattr(ac, "FALLBACK_LOG", tmp_path / "a" / "burn.jsonl")
    salt_a = ac.chain_salt()
    monkeypatch.setattr(ac, "FALLBACK_LOG", tmp_path / "b" / "burn.jsonl")
    salt_b = ac.chain_salt()
    assert salt_a != salt_b


def test_chain_hash_depends_on_previous(tmp_path: Path) -> None:
    """Each record's hash is a function of the previous record's hash, so
    substituting even a single earlier record invalidates every subsequent
    chain_hash. This is the "chain" in hash-chain.
    """
    log, path = _new_log_at(tmp_path)
    for i in range(2):
        log.append(
            session_id="s1",
            user_id="u1",
            entity_type="person",
            entity_hash=f"h_{i}",
            match_context=f"ctx_{i}",
            severity="low",
        )
    lines = path.read_text(encoding="utf-8").splitlines()
    rec_a = json.loads(lines[0])
    rec_b = json.loads(lines[1])
    # The second record's payload (sans chain_hash) hashed with the first
    # record's chain_hash prepended must reproduce the second chain_hash.
    payload_b = {k: v for k, v in rec_b.items() if k != "chain_hash"}
    assert _compute_chain_hash(rec_a["chain_hash"], payload_b) == rec_b["chain_hash"]
