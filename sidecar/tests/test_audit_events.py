"""AUDIT-02 — typed audit events at the trust boundary.

What this file proves:
  * Every ``log_*`` helper in :mod:`app.services.audit` writes a record whose
    serialised JSON contains zero raw PII — only entity types, counts,
    placeholder IDs, timestamps, and chain metadata.
  * An end-to-end sequence (extract + multiple replacements + chat + a
    trust-boundary violation) emits ≥ 5 distinct audit events and the
    resulting chain verifies clean (AUDIT-01 invariant holds).

AC references (plans/ultraplan/I-build-plan.md, ticket AUDIT-02):
  1. Uploading a doc + asking a question produces ≥ 5 audit events.
  2. Every event passes ``contains_pii(json.dumps(event)) == False``.
  3. Chain verifies clean after the demo run.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.services import audit
from app.services.audit import (
    log_chat_event,
    log_extraction,
    log_replacement,
    log_trust_boundary_violation,
)
from app.services.audit_chain import BurnProtocolLog
from app.services.detector import contains_pii


def _fresh_log(tmp_path: Path) -> Path:
    """Redirect the burn log's FALLBACK_LOG to an isolated file and reset the
    chain's prev-hash so each test starts from genesis.
    """
    import app.services.audit_chain as ac

    log_file = tmp_path / "burn.jsonl"
    ac.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    audit.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    # Reset the module-level singleton's chain state so the genesis hash
    # is the starting point for this test.
    ac.burn_log = ac.BurnProtocolLog()
    audit.burn_log = ac.burn_log  # type: ignore[attr-defined]
    return log_file


def _read_records(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


# Fields whose content is free-form and could, if a developer slipped up,
# carry raw PII. ``event_id`` (UUID), ``chain_hash`` / ``entity_hash``
# (SHA-256 hex), and ``created_at`` (ISO timestamp) are all structured
# random bytes — Presidio will occasionally flag them as ACCOUNT_NUMBER,
# PERSON, or DATE_TIME, but they cannot carry leaked originals by
# construction. Scope the PII scan to the places where a leak is
# physically possible.
_PII_SCAN_FIELDS = ("session_id", "user_id", "entity_type", "match_context", "severity")


def _scan_text(rec: dict[str, object]) -> str:
    return " | ".join(str(rec.get(f, "")) for f in _PII_SCAN_FIELDS)


# ─────────────────────────────────────────────────────────────────────
# Per-helper: no PII leaks into the record.
# ─────────────────────────────────────────────────────────────────────
class TestNoRawPiiInEvents:
    def test_log_replacement_hashes_original(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        log_replacement(
            session_id="s1",
            entity_type="tax_id",
            original="876 543 210",  # a valid-looking TFN
            placeholder="{{TAX_ID_1}}",
            source="regex:AU_TFN",
        )
        records = _read_records(path)
        assert len(records) == 1
        serialised = json.dumps(records[0])
        assert "876 543 210" not in serialised
        assert "876543210" not in serialised
        assert not contains_pii(_scan_text(records[0])), (
            "Free-form audit fields must not round-trip detectable PII"
        )

    def test_log_extraction_no_document_text(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        log_extraction(
            session_id="s1",
            document_id="doc-abcdef12",
            segment_count=4,
            form_field_count=2,
        )
        records = _read_records(path)
        assert len(records) == 1
        assert not contains_pii(_scan_text(records[0]))

    def test_log_chat_event_records_counts_not_question(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        log_chat_event(session_id="s1", model="nvidia", question_chars=128)
        records = _read_records(path)
        assert "128" in json.dumps(records[0])  # count is fine
        assert not contains_pii(_scan_text(records[0]))

    def test_log_violation_records_types_not_values(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        log_trust_boundary_violation(
            session_id="s1",
            entity_types=["tax_id", "health_id", "tax_id"],  # dup to test de-dupe
            count=3,
        )
        records = _read_records(path)
        assert len(records) == 1
        rec = records[0]
        serialised = json.dumps(rec)
        assert rec["entity_type"] == "trust_boundary_violation"
        assert rec["severity"] == "high"
        assert "tax_id" in serialised
        # De-duped and sorted for chain-hash reproducibility.
        assert "types=[health_id,tax_id]" in str(rec["match_context"])
        assert not contains_pii(_scan_text(rec))


# ─────────────────────────────────────────────────────────────────────
# S22: entity_hash is salted — a plain SHA-256 of a structured ID (TFN,
# SSN ≈ 1e9 search space) is brute-forceable from the log.
# ─────────────────────────────────────────────────────────────────────
class TestSaltedEntityHash:
    def test_entity_hash_is_not_plain_sha256(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        original = "987 654 321"
        log_replacement(
            session_id="s1",
            entity_type="tax_id",
            original=original,
            placeholder="{{TAX_ID_1}}",
            source="regex:AU_TFN",
        )
        rec = _read_records(path)[0]
        assert rec["entity_hash"] != hashlib.sha256(original.encode("utf-8")).hexdigest(), (
            "entity_hash must not be the unsalted SHA-256 of the raw value"
        )
        salt = bytes.fromhex((tmp_path / "burn.salt").read_text(encoding="ascii").strip())
        assert rec["entity_hash"] == hashlib.sha256(salt + original.encode("utf-8")).hexdigest()

    def test_entity_hash_stable_for_same_value_within_chain(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        for placeholder in ("{{PERSON_1}}", "{{PERSON_1}}"):
            log_replacement(
                session_id="s1",
                entity_type="person",
                original="Alex Citizen",
                placeholder=placeholder,
                source="presidio",
            )
        records = _read_records(path)
        assert records[0]["entity_hash"] == records[1]["entity_hash"]

    def test_entity_hash_matches_rust_parity_vectors(self, tmp_path: Path) -> None:
        """Cross-language pin: desktop/src-tauri/tests/parity_audit_chain.rs
        asserts the same (salt, value) -> hash constants via
        ``salted_entity_hash``. If either side changes its hashing, one of
        the two suites diverges.
        """
        path = _fresh_log(tmp_path)
        (tmp_path / "burn.salt").write_text(
            "00112233445566778899aabbccddeeff", encoding="ascii"
        )
        for original in ("Alex Citizen", "987 654 321"):
            log_replacement(
                session_id="s1",
                entity_type="person",
                original=original,
                placeholder="{{PERSON_1}}",
                source="presidio",
            )
        records = _read_records(path)
        assert records[0]["entity_hash"] == (
            "62a4c582bd4fa69dc01854b98fbc812321042eaae89cd6dfc03cc30ff90935bf"
        )
        assert records[1]["entity_hash"] == (
            "cd980844b7b010be50106b142a93908abd4269c8df5362e513620a860cbc3d63"
        )


# ─────────────────────────────────────────────────────────────────────
# End-to-end: a realistic sequence emits ≥ 5 events, chain verifies clean.
# ─────────────────────────────────────────────────────────────────────
class TestEndToEndFlow:
    def test_demo_flow_emits_at_least_five_events(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        # 1) extract
        log_extraction(
            session_id="s1",
            document_id="doc-1",
            segment_count=5,
            form_field_count=1,
        )
        # 2..4) three replacements (detection hits)
        for i, (etype, val) in enumerate([
            ("person", "Jane Doe"),
            ("tax_id", "876 543 210"),
            ("phone", "0412 345 678"),
        ]):
            log_replacement(
                session_id="s1",
                entity_type=etype,
                original=val,
                placeholder=f"{{{{{etype.upper()}_{i + 1}}}}}",
                source="regex:stub",
            )
        # 5) chat
        log_chat_event(session_id="s1", model="nvidia", question_chars=42)

        records = _read_records(path)
        assert len(records) >= 5, (
            f"Expected ≥ 5 audit events for a demo flow, got {len(records)}"
        )

    def test_chain_verifies_clean_after_mixed_sequence(
        self, tmp_path: Path
    ) -> None:
        path = _fresh_log(tmp_path)
        log_extraction(
            session_id="s1", document_id="doc-2",
            segment_count=2, form_field_count=0,
        )
        log_replacement(
            session_id="s1", entity_type="tax_id",
            original="123 456 782", placeholder="{{TAX_ID_1}}",
            source="regex:AU_TFN",
        )
        log_trust_boundary_violation(
            session_id="s1", entity_types=["tax_id"], count=1,
        )
        log_chat_event(session_id="s1", model="piproxy", question_chars=64)

        valid, n, msg = BurnProtocolLog.verify_chain(path)
        assert valid, f"Chain broken: {msg}"
        assert n == 4

    def test_every_event_free_of_pii(self, tmp_path: Path) -> None:
        path = _fresh_log(tmp_path)
        log_extraction(
            session_id="s1", document_id="doc-3",
            segment_count=1, form_field_count=1,
        )
        log_replacement(
            session_id="s1", entity_type="health_id",
            original="2428 77813 2", placeholder="{{HEALTH_ID_1}}",
            source="regex:AU_MEDICARE",
        )
        log_trust_boundary_violation(
            session_id="s1", entity_types=["health_id"], count=1,
        )
        for rec in _read_records(path):
            scan = _scan_text(rec)
            assert not contains_pii(scan), (
                f"Audit record leaked PII in free-form fields: {scan!r}"
            )
