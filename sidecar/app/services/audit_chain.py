import hashlib
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.services.audit_crypto import decrypt_line, encrypt_line

log = logging.getLogger(__name__)


def _default_log_path() -> Path:
    """Resolve the burn-log location without ever touching the CWD.

    ``CLOAK_AUDIT_LOG`` wins (the desktop launcher points it at the OS
    app-data dir); otherwise anchor to the sidecar package dir alongside
    the other runtime state (``var/uploads``). A CWD-relative default
    previously dropped ``data/burn_protocol.jsonl`` into whatever
    directory the sidecar was launched from — including the repo root.
    """
    env = os.environ.get("CLOAK_AUDIT_LOG", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent.parent / "var" / "burn_protocol.jsonl"


FALLBACK_LOG = _default_log_path()

# Genesis hash: 32 zero bytes rendered as 64 hex chars. Seeds the chain so
# the first real event's hash is a pure function of (genesis, payload).
_GENESIS_HASH = "0" * 64


def chain_salt() -> bytes:
    """Per-chain random salt for entity hashing.

    An unsalted SHA-256 of a structured ID (TFN, SSN, Medicare — ~1e9
    search spaces) is brute-forceable, so audit ``entity_hash`` values
    are computed as ``SHA256(salt || value)``. The salt is minted once
    per chain and stored next to the log file — local-trust, it never
    leaves the machine. Resolved fresh on every call (no caching) so
    tests that redirect ``FALLBACK_LOG`` get an isolated salt.
    """
    path = FALLBACK_LOG.with_suffix(".salt")
    try:
        existing = path.read_text(encoding="ascii").strip()
        if existing:
            return bytes.fromhex(existing)
    except (OSError, ValueError):
        pass
    salt = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(salt.hex() + "\n", encoding="ascii")
    return salt


def _compute_chain_hash(prev_hash: str, record_payload: dict) -> str:
    """Compute SHA-256 chain hash over the previous hash and full record payload.

    The hash covers every field except ``chain_hash`` itself, ensuring that
    any tampering with record content breaks the chain.

    Canonicalisation: RFC 8785 (JCS) is the ideal; we apply its two
    determinism-critical rules — ``sort_keys=True`` (lexicographic member
    ordering) and ``separators=(",", ":")`` (no incidental whitespace).
    Full JCS additionally mandates IEEE-754 number-to-shortest-round-trip
    and NFC Unicode normalisation; audit payloads here are ASCII-only
    strings + an ISO timestamp (``created_at``) + a hex digest
    (``entity_hash``), so those extra rules are a no-op for us.
    Re-visit if a future field carries floats or non-NFC Unicode.
    """
    canonical = json.dumps(record_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(
        (prev_hash + canonical).encode("utf-8")
    ).hexdigest()


class BurnProtocolLog:
    def __init__(self):
        self._prev_chain_hash = _GENESIS_HASH

    def append(
        self,
        session_id: str,
        user_id: str,
        entity_type: str,
        entity_hash: str,
        match_context: str,
        severity: str,
    ) -> str:
        event_id = str(uuid.uuid4())
        # Second-precision timestamp: microseconds like "02.117811" get flagged
        # by Presidio's PhoneRecognizer as an Australian landline and trip our
        # own no-raw-PII audit invariant. Seconds are enough for ordering.
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        # Build payload (everything except chain_hash) for hashing
        payload = {
            "event_id": event_id,
            "session_id": session_id,
            "user_id": user_id,
            "entity_type": entity_type,
            "entity_hash": entity_hash,
            "match_context": match_context,
            "severity": severity,
            "created_at": created_at,
        }

        chain_hash = _compute_chain_hash(self._prev_chain_hash, payload)
        self._prev_chain_hash = chain_hash

        record = {**payload, "chain_hash": chain_hash}
        # Try DB insert, fallback to JSONL
        self._write_fallback(record)
        return event_id

    def _write_fallback(self, record: dict) -> None:
        FALLBACK_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record)
        with open(FALLBACK_LOG, "a", encoding="utf-8") as f:
            f.write(encrypt_line(line) + "\n")
            # Explicit flush + fsync so the OS page cache is committed to
            # durable storage before the file handle closes.  Without this,
            # a hard kill of the sidecar process can leave the final lines
            # of the burn log in kernel write buffers and lose them.
            f.flush()
            import os as _os
            _os.fsync(f.fileno())

    def flush_and_fsync(self) -> None:
        """Flush and fsync the burn log to durable storage.

        Called by the /api/shutdown endpoint before the process exits so
        that the last in-memory state of the chain hash is committed.  This
        is a no-op if the log file does not yet exist.
        """
        if not FALLBACK_LOG.exists():
            return
        import os as _os
        with open(FALLBACK_LOG, "a", encoding="utf-8") as f:
            f.flush()
            _os.fsync(f.fileno())

    @staticmethod
    def verify_chain(log_path: Path | None = None) -> tuple[bool, int, str]:
        """Verify the SHA-256 hash chain of a burn log file.

        Reads every JSONL record and re-computes each chain_hash from the
        previous hash and the record payload. If any hash does not match,
        the chain is broken (indicating tampering or corruption).

        Args:
            log_path: Path to the JSONL burn log. Defaults to FALLBACK_LOG.

        Returns:
            Tuple of (is_valid, records_checked, error_message).
            On success: (True, N, "").
            On failure: (False, line_number_of_failure, description).
        """
        path = log_path or FALLBACK_LOG
        if not path.exists():
            return True, 0, ""

        prev_hash = _GENESIS_HASH
        line_no = 0

        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line_no += 1
                line = line.strip()
                if not line:
                    continue

                plaintext = decrypt_line(line)
                if not plaintext:
                    return False, line_no, f"Undecryptable line {line_no}"
                try:
                    record = json.loads(plaintext)
                except json.JSONDecodeError as exc:
                    return False, line_no, f"Invalid JSON at line {line_no}: {exc}"

                stored_hash = record.get("chain_hash", "")
                # Reconstruct the payload (everything except chain_hash)
                payload = {k: v for k, v in record.items() if k != "chain_hash"}
                expected_hash = _compute_chain_hash(prev_hash, payload)

                if expected_hash != stored_hash:
                    return (
                        False,
                        line_no,
                        f"Chain broken at line {line_no} (event_id={record.get('event_id', '?')}): "
                        f"expected {expected_hash[:16]}..., got {stored_hash[:16]}...",
                    )

                prev_hash = stored_hash

        log.info("Burn log chain verified: %d records, all valid", line_no)
        return True, line_no, ""


burn_log = BurnProtocolLog()
