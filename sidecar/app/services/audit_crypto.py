"""At-rest encryption for the burn-protocol log (AUDIT-03).

The burn log already contains only hashed PII + placeholders + metadata —
no raw sensitive values. This layer is defence-in-depth: encrypting the
audit stream at rest limits metadata exposure if the disk is exfiltrated.

When ``AUDIT_ENCRYPTION_KEY`` is set, every JSONL line is written as a
Fernet token (AES-128-CBC + HMAC-SHA256, url-safe base64). Reads transparently
detect and decrypt both formats, so a file partially written in plaintext
(pre-key provisioning) and partially encrypted remains readable.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet | None:
    # No caching: settings.audit_encryption_key is read fresh on every
    # append/read so tests and ops can rotate the key without a restart.
    # Audit writes are rare (once per detection event), so the cost is
    # trivial compared to the correctness win.
    key = settings.audit_encryption_key
    if not key:
        return None
    return Fernet(key.encode("ascii"))


def encrypt_line(plaintext: str) -> str:
    """Encrypt one JSONL line for disk write.

    Returns the Fernet token (url-safe base64, no embedded newlines), so it
    can be written with a single trailing ``\\n`` like any JSONL record.
    Falls back to plaintext when no key is configured.
    """
    f = _fernet()
    if f is None:
        return plaintext
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_line(line: str) -> str:
    """Decrypt one stored line; pass through plaintext lines untouched.

    Plaintext JSON starts with ``{``; anything else is treated as a Fernet
    token and decrypted. If a key is required and missing, or the token is
    tampered/corrupted, returns an empty string so the caller can skip that
    record without crashing chain traversal.
    """
    if not line:
        return ""
    if line.startswith("{"):
        return line
    f = _fernet()
    if f is None:
        return ""
    try:
        return f.decrypt(line.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def generate_key() -> str:
    """Mint a fresh Fernet key for operators to provision.

    Typical use from a shell: ``python -c 'from app.services.audit_crypto
    import generate_key; print(generate_key())'``.
    """
    return Fernet.generate_key().decode("ascii")
