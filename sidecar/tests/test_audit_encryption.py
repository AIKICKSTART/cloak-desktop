"""AUDIT-03 — verify at-rest encryption round-trips cleanly and stays chain-safe."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import app.services.audit_chain as ac
from app.services import audit
from app.services.audit_crypto import decrypt_line, encrypt_line, generate_key


def _provision_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = generate_key()
    monkeypatch.setattr("app.config.settings.audit_encryption_key", key)
    return key


def test_encrypt_line_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    _provision_key(monkeypatch)
    token = encrypt_line('{"hello":"world"}')
    assert not token.startswith("{"), "ciphertext must not look like plaintext"
    assert decrypt_line(token) == '{"hello":"world"}'


def test_encrypt_line_plaintext_passthrough_when_no_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.config.settings.audit_encryption_key", None)
    assert encrypt_line('{"a":1}') == '{"a":1}'
    assert decrypt_line('{"a":1}') == '{"a":1}'


def test_burn_log_writes_ciphertext_and_read_decrypts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    _provision_key(monkeypatch)
    log_file = tmp_path / "burn.jsonl"
    monkeypatch.setattr(ac, "FALLBACK_LOG", log_file)
    monkeypatch.setattr(audit, "FALLBACK_LOG", log_file)
    fresh = ac.BurnProtocolLog()
    monkeypatch.setattr(ac, "burn_log", fresh)
    monkeypatch.setattr(audit, "burn_log", fresh)

    audit.log_replacement(
        session_id="s1",
        entity_type="tax_id",
        original="123-45-6789",
        placeholder="{{TAX_ID_1}}",
        source="regex:US_SSN",
    )

    on_disk = log_file.read_text(encoding="utf-8").strip()
    assert on_disk, "line must be written"
    assert not on_disk.startswith("{"), "plaintext leaked to disk"
    assert "tax_id" not in on_disk, "entity_type visible in ciphertext"

    events = audit.read_session_events("s1")
    assert len(events) == 1
    assert events[0]["entity_type"] == "tax_id"
    assert events[0]["session_id"] == "s1"
    assert "123-45-6789" not in json.dumps(events[0]), "raw PII must not round-trip"


def test_verify_chain_works_on_encrypted_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    _provision_key(monkeypatch)
    log_file = tmp_path / "burn.jsonl"
    monkeypatch.setattr(ac, "FALLBACK_LOG", log_file)
    monkeypatch.setattr(audit, "FALLBACK_LOG", log_file)
    fresh = ac.BurnProtocolLog()
    monkeypatch.setattr(ac, "burn_log", fresh)
    monkeypatch.setattr(audit, "burn_log", fresh)

    for i in range(3):
        audit.log_replacement(
            session_id="s2",
            entity_type="person",
            original=f"User {i}",
            placeholder=f"{{{{PERSON_{i}}}}}",
            source="presidio",
        )

    valid, count, err = ac.BurnProtocolLog.verify_chain(log_file)
    assert valid, f"chain broken: {err}"
    assert count == 3


def test_mixed_plaintext_and_encrypted_lines_readable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Files written before key provisioning must stay readable after."""
    log_file = tmp_path / "burn.jsonl"
    # Line 1: plaintext (pre-provisioning).
    monkeypatch.setattr("app.config.settings.audit_encryption_key", None)
    monkeypatch.setattr(ac, "FALLBACK_LOG", log_file)
    monkeypatch.setattr(audit, "FALLBACK_LOG", log_file)
    fresh = ac.BurnProtocolLog()
    monkeypatch.setattr(ac, "burn_log", fresh)
    monkeypatch.setattr(audit, "burn_log", fresh)
    audit.log_replacement(
        session_id="s3", entity_type="email", original="a@b.co",
        placeholder="{{EMAIL_1}}", source="presidio",
    )

    # Line 2: provision key, append encrypted.
    _provision_key(monkeypatch)
    audit.log_replacement(
        session_id="s3", entity_type="phone", original="555",
        placeholder="{{PHONE_1}}", source="regex",
    )

    events = audit.read_session_events("s3")
    assert len(events) == 2
    assert {e["entity_type"] for e in events} == {"email", "phone"}


def test_decrypt_passes_plaintext_through_when_key_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored plaintext line (leading '{') must still round-trip
    untouched even after a key has been provisioned — keeps the
    back-compat read path working during rotation."""
    _provision_key(monkeypatch)
    plaintext = '{"still":"readable"}'
    assert decrypt_line(plaintext) == plaintext


def test_decrypt_corrupted_token_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tampered/corrupted Fernet token must not raise — return ''
    so chain traversal can skip the record instead of crashing."""
    _provision_key(monkeypatch)
    token = encrypt_line('{"a":1}')
    mid = len(token) // 2
    corrupted = token[:mid] + ("X" if token[mid] != "X" else "Y") + token[mid + 1:]
    assert decrypt_line(corrupted) == ""
