"""Phase 1 — encrypted mapping vault.

Pins the AES-GCM seal/open contract used by :class:`app.session.Session`
to keep the placeholder ↔ original map off-heap between requests. The
vault derives per-session keys via HKDF from the shared master env, so
the same blob cannot be opened under a different session_id even when
the master key is correct.
"""

from __future__ import annotations

import pytest

from app.services.mapping_vault import Vault, VaultTamper


def _set_master(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.setenv("SECURITY_VAULT_MASTER_KEY", key)
    monkeypatch.delenv("VAULT_MASTER_KEY", raising=False)


def test_round_trip_restores_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_master(monkeypatch, "unit-test-master-key-round-trip")
    v = Vault()
    mapping = {"{{PERSON_1}}": "Jane Doe", "{{EMAIL_1}}": "jane@example.com"}
    blob = v.seal(mapping, session_id="sess_alpha")
    assert isinstance(blob, (bytes, bytearray))
    assert v.unseal(blob, session_id="sess_alpha") == mapping


def test_empty_mapping_round_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_master(monkeypatch, "unit-test-master-key-empty")
    v = Vault()
    blob = v.seal({}, session_id="sess_empty")
    assert v.unseal(blob, session_id="sess_empty") == {}


def test_two_seals_of_same_mapping_differ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nonces must be random — identical plaintext seals MUST NOT produce
    identical ciphertexts. Equal blobs would leak equality-of-inputs to
    a disk observer."""
    _set_master(monkeypatch, "unit-test-master-key-nonce")
    v = Vault()
    mapping = {"{{PERSON_1}}": "same person"}
    a = v.seal(mapping, session_id="sess_nonce")
    b = v.seal(mapping, session_id="sess_nonce")
    assert a != b
    assert v.unseal(a, session_id="sess_nonce") == mapping
    assert v.unseal(b, session_id="sess_nonce") == mapping


def test_wrong_session_id_raises_vault_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_master(monkeypatch, "unit-test-master-key-cross-session")
    v = Vault()
    blob = v.seal({"{{PERSON_1}}": "Jane"}, session_id="sess_a")
    with pytest.raises(VaultTamper):
        v.unseal(blob, session_id="sess_b")


def test_wrong_master_key_raises_vault_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_master(monkeypatch, "key-one")
    v = Vault()
    blob = v.seal({"{{PERSON_1}}": "Jane"}, session_id="sess_master")

    _set_master(monkeypatch, "key-two")
    v2 = Vault()
    with pytest.raises(VaultTamper):
        v2.unseal(blob, session_id="sess_master")


def test_tampered_ciphertext_raises_vault_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_master(monkeypatch, "unit-test-master-key-tamper")
    v = Vault()
    blob = bytearray(v.seal({"{{PERSON_1}}": "Jane"}, session_id="sess_t"))
    # Flip a byte deep enough that it cannot land on the nonce (first 12 B).
    blob[-1] ^= 0x01
    with pytest.raises(VaultTamper):
        v.unseal(bytes(blob), session_id="sess_t")


def test_truncated_blob_raises_vault_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_master(monkeypatch, "unit-test-master-key-short")
    v = Vault()
    with pytest.raises(VaultTamper):
        v.unseal(b"\x00\x01", session_id="sess_short")


def test_vault_master_key_alias_env_is_honoured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``VAULT_MASTER_KEY`` is the rollback alias for
    ``SECURITY_VAULT_MASTER_KEY`` — seal/open under one must open under
    the other if only the alias is set."""
    monkeypatch.delenv("SECURITY_VAULT_MASTER_KEY", raising=False)
    monkeypatch.setenv("VAULT_MASTER_KEY", "alias-only-key")
    v = Vault()
    blob = v.seal({"{{PERSON_1}}": "Jane"}, session_id="sess_alias")
    assert v.unseal(blob, session_id="sess_alias") == {"{{PERSON_1}}": "Jane"}


def test_unset_env_generates_persistent_random_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path,
) -> None:
    """S14: with no env key the vault must mint + persist a per-install
    random key — never fall back to the publicly-known demo literal."""
    monkeypatch.delenv("SECURITY_VAULT_MASTER_KEY", raising=False)
    monkeypatch.delenv("VAULT_MASTER_KEY", raising=False)
    key_file = tmp_path / "vault_master_key"
    monkeypatch.setenv("SECURITY_VAULT_KEY_FILE", str(key_file))

    v = Vault()
    blob = v.seal({"{{PERSON_1}}": "Jane"}, session_id="sess_gen")

    assert key_file.exists()
    content = key_file.read_bytes()
    assert b"demo-ephemeral-key-change-me-in-prod" not in content
    assert len(content.strip()) >= 32
    # Stable across instances — the key is read back from disk.
    assert Vault().unseal(blob, session_id="sess_gen") == {"{{PERSON_1}}": "Jane"}


def test_demo_literal_env_key_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S14: the repo-public demo literal must be refused even when set
    explicitly — it cannot protect anything."""
    monkeypatch.setenv(
        "SECURITY_VAULT_MASTER_KEY", "demo-ephemeral-key-change-me-in-prod",
    )
    monkeypatch.delenv("VAULT_MASTER_KEY", raising=False)
    with pytest.raises(RuntimeError, match="demo literal"):
        Vault().seal({"{{PERSON_1}}": "Jane"}, session_id="sess_literal")


# ---------------------------------------------------------------------------
# Session + SessionStore integration
# ---------------------------------------------------------------------------

from app.session import Session, SessionStore  # noqa: E402


def _fresh_session(document_id: str = "doc_test") -> Session:
    return Session(document_id=document_id, filename="t.pdf", pdf_bytes=b"")


def test_session_property_round_trips_through_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_master(monkeypatch, "unit-test-session-rt")
    s = _fresh_session()
    s.placeholder_to_synthetic = {"{{PERSON_1}}": "Jane Doe"}
    s.value_to_placeholder = {"jane doe": "{{PERSON_1}}"}

    s.seal_mappings()
    assert s._plain_forward is None and s._sealed_forward is not None
    assert s._plain_reverse is None and s._sealed_reverse is not None

    # Access via the public property transparently unseals.
    assert s.placeholder_to_synthetic == {"{{PERSON_1}}": "Jane Doe"}
    assert s.value_to_placeholder == {"jane doe": "{{PERSON_1}}"}


def test_session_dict_mutations_persist_across_seal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Callers mutate in place (``session.placeholder_to_synthetic[k] = v``)
    — those mutations MUST survive a seal → unseal cycle."""
    _set_master(monkeypatch, "unit-test-session-mut")
    s = _fresh_session()
    s.placeholder_to_synthetic["{{PERSON_1}}"] = "Jane"
    s.placeholder_to_synthetic["{{PERSON_2}}"] = "Bob"
    s.placeholder_to_synthetic.pop("{{PERSON_1}}")

    s.seal_mappings()
    assert s.placeholder_to_synthetic == {"{{PERSON_2}}": "Bob"}


def test_session_sealed_blobs_are_document_id_scoped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blob sealed for document_id=A MUST NOT open under a session
    with document_id=B — prevents copy-paste cross-session attacks."""
    _set_master(monkeypatch, "unit-test-session-scope")
    a = _fresh_session("doc_a")
    a.placeholder_to_synthetic = {"{{PERSON_1}}": "secret"}
    a.seal_mappings()

    b = _fresh_session("doc_b")
    b._sealed_forward = a._sealed_forward
    with pytest.raises(VaultTamper):
        _ = b.placeholder_to_synthetic


def test_session_empty_mapping_seals_to_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty dict should NOT allocate a sealed blob — the whole point
    is to keep memory lean when nothing's been mapped."""
    _set_master(monkeypatch, "unit-test-session-empty")
    s = _fresh_session()
    _ = s.placeholder_to_synthetic  # materialise the empty dict
    s.seal_mappings()
    assert s._sealed_forward is None


class _ClockStub:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_session_store_evicts_past_ttl(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    _set_master(monkeypatch, "unit-test-store-evict")
    clock = _ClockStub()
    st = SessionStore(
        upload_dir=tmp_path, ttl_seconds=60.0, seal_idle_seconds=1000.0,
        clock=clock,
    )
    s = st.create("t.pdf", b"%PDF-1.4 junk")
    assert st.get(s.document_id) is s

    clock.advance(61.0)
    evicted = st.gc()
    assert evicted == 1
    assert st.get(s.document_id) is None


def test_session_store_eviction_unlinks_upload_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """S15: the raw uploaded document must not outlive its session on disk."""
    _set_master(monkeypatch, "unit-test-store-unlink")
    clock = _ClockStub()
    st = SessionStore(
        upload_dir=tmp_path, ttl_seconds=60.0, seal_idle_seconds=1000.0,
        clock=clock,
    )
    s = st.create("t.pdf", b"%PDF-1.4 junk")
    assert s.pdf_path is not None and s.pdf_path.exists()

    clock.advance(61.0)
    assert st.gc() == 1
    assert not s.pdf_path.exists(), "evicted session left its raw upload on disk"


def test_session_store_seals_idle_session_dicts(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Past ``seal_idle_seconds`` but not past TTL, a session's plaintext
    mapping dicts must get sealed so an idle heap dump shows ciphertext."""
    _set_master(monkeypatch, "unit-test-store-seal-idle")
    clock = _ClockStub()
    st = SessionStore(
        upload_dir=tmp_path, ttl_seconds=3600.0, seal_idle_seconds=10.0,
        clock=clock,
    )
    s = st.create("t.pdf", b"%PDF-1.4 junk")
    s.placeholder_to_synthetic["{{PERSON_1}}"] = "Jane"

    clock.advance(11.0)
    st.gc()
    assert s._plain_forward is None
    assert s._sealed_forward is not None
    # ...and the property still works:
    assert s.placeholder_to_synthetic == {"{{PERSON_1}}": "Jane"}


def test_session_store_get_resets_idle_clock(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """``get`` must touch ``last_accessed`` so an active session is not
    evicted mid-conversation just because it's been around a while."""
    _set_master(monkeypatch, "unit-test-store-touch")
    clock = _ClockStub()
    st = SessionStore(
        upload_dir=tmp_path, ttl_seconds=30.0, seal_idle_seconds=1000.0,
        clock=clock,
    )
    s = st.create("t.pdf", b"%PDF-1.4 junk")

    clock.advance(25.0)
    assert st.get(s.document_id) is s  # touches last_accessed

    clock.advance(25.0)  # 50s since create, but only 25s since last_accessed
    st.gc()
    assert st.get(s.document_id) is s


def test_session_store_gc_runs_on_create(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The plan calls gc() from ``create()`` so long-running processes
    never accumulate stale sessions between requests."""
    _set_master(monkeypatch, "unit-test-store-gc-on-create")
    clock = _ClockStub()
    st = SessionStore(
        upload_dir=tmp_path, ttl_seconds=10.0, seal_idle_seconds=1000.0,
        clock=clock,
    )
    stale = st.create("old.pdf", b"%PDF-1.4 junk")
    clock.advance(11.0)

    fresh = st.create("new.pdf", b"%PDF-1.4 junk")
    assert st.get(stale.document_id) is None
    assert st.get(fresh.document_id) is fresh
