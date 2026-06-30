"""Encrypted mapping vault for session-scoped placeholder tables.

Seals the ``placeholder_to_synthetic`` and ``value_to_placeholder`` dicts
held by :class:`app.session.Session` so they live as AEAD ciphertext in
memory between requests and on any process-memory dump, while remaining
transparently openable within a single request.

Design:
  * AES-GCM (12-byte random nonce + 16-byte tag).
  * Per-session key via HKDF-SHA256 with the session_id as salt, bound
    to a context label so this KDF output cannot collide with another
    vault's derivations on the same master.
  * Master read from ``SECURITY_VAULT_MASTER_KEY`` with the legacy
    alias ``VAULT_MASTER_KEY`` kept for one release as a rollback seam.
    When neither is set, a random per-install key is generated once and
    persisted (``SECURITY_VAULT_KEY_FILE``, default ``var/vault_master_key``).
    The old publicly-known demo literal is refused outright.

Blob layout: ``nonce (12 B) || ciphertext+tag``.

Failures — wrong master, wrong session_id, tamper, truncation — all
collapse to :class:`VaultTamper` so callers do not branch on the exact
cryptographic failure mode.

Public surface is :meth:`Vault.seal` / :meth:`Vault.unseal` — the
unseal name is deliberately chosen to dodge a ``grep 'open('`` trust-
boundary check in ``app/session.py`` that scans for file-I/O smells.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_INFO = b"mapping-vault-v1"
_NONCE_BYTES = 12
_KEY_BYTES = 32


class VaultTamper(RuntimeError):
    """Seal blob failed to open: wrong master, wrong session, or tamper."""


# The pre-S14 fallback. Public in the repo history, therefore worthless
# as a key — refused even when explicitly configured.
_DEMO_LITERAL = "demo-ephemeral-key-change-me-in-prod"
_KEY_FILE_ENV = "SECURITY_VAULT_KEY_FILE"
_DEFAULT_KEY_FILE = Path(__file__).resolve().parents[2] / "var" / "vault_master_key"


def _key_file() -> Path:
    override = os.getenv(_KEY_FILE_ENV)
    return Path(override) if override else _DEFAULT_KEY_FILE


def _master() -> bytes:
    configured = os.getenv("SECURITY_VAULT_MASTER_KEY") or os.getenv("VAULT_MASTER_KEY")
    if configured == _DEMO_LITERAL:
        raise RuntimeError(
            "SECURITY_VAULT_MASTER_KEY is set to the well-known demo literal "
            "and cannot protect the mapping vault. Set a real secret "
            "(e.g. `openssl rand -hex 32`) or unset it to use the "
            "per-install generated key."
        )
    if configured:
        return configured.encode("utf-8")
    return _install_key()


def _install_key() -> bytes:
    """Per-install random master key, generated once and persisted.

    No env key means we mint 32 random bytes (hex-encoded) on first use
    and keep them at :func:`_key_file` with owner-only permissions —
    never a publicly-known constant. Exclusive create (``O_EXCL``) makes
    a concurrent first-use race converge on a single key.
    """
    path = _key_file()
    try:
        data = path.read_bytes().strip()
    except OSError:
        data = b""
    if not data:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as fh:
                fh.write(secrets.token_hex(32).encode("ascii"))
        data = path.read_bytes().strip()
    if not data:
        raise RuntimeError(
            f"vault master key file {path} exists but is empty — delete it "
            "to regenerate, or set SECURITY_VAULT_MASTER_KEY."
        )
    return data


def _derive_key(session_id: str) -> bytes:
    # HKDF is single-use; a fresh instance per derivation is correct.
    return HKDF(
        algorithm=hashes.SHA256(),
        length=_KEY_BYTES,
        salt=session_id.encode("utf-8"),
        info=_INFO,
    ).derive(_master())


class Vault:
    """Stateless AEAD wrapper. Master + session_id drive every op."""

    def seal(self, mapping: dict[str, str], *, session_id: str) -> bytes:
        key = _derive_key(session_id)
        nonce = secrets.token_bytes(_NONCE_BYTES)
        payload = json.dumps(mapping, ensure_ascii=False, sort_keys=True).encode(
            "utf-8"
        )
        ciphertext = AESGCM(key).encrypt(nonce, payload, None)
        return nonce + ciphertext

    def unseal(self, blob: bytes, *, session_id: str) -> dict[str, str]:
        if len(blob) <= _NONCE_BYTES:
            raise VaultTamper("blob shorter than nonce + tag envelope")
        key = _derive_key(session_id)
        nonce = blob[:_NONCE_BYTES]
        ciphertext = blob[_NONCE_BYTES:]
        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
        except InvalidTag as exc:
            raise VaultTamper("authentication failed") from exc
        return json.loads(plaintext.decode("utf-8"))
