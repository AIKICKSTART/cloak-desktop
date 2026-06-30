from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.llm_client import (
    TrustBoundaryViolation,
    _enforce_trust_boundary,
    build_user_prompt,
)


def test_enforce_trust_boundary_allows_placeholder_only_text() -> None:
    # Placeholders + neutral words — no PII. Must not raise.
    _enforce_trust_boundary(
        "Summarise the claim by {{PERSON_1}} at {{ADDRESS_1}} under {{ACCOUNT_1}}."
    )


def test_enforce_trust_boundary_blocks_raw_pii() -> None:
    with pytest.raises(TrustBoundaryViolation):
        _enforce_trust_boundary("Summarise the claim by John Smith.")


def test_enforce_trust_boundary_blocks_valid_tfn(tmp_path: Path) -> None:
    """TRUST-01 AC: a prompt containing a valid TFN must be blocked.

    ``123 456 782`` is a real checksum-valid Australian TFN fixture; it
    must never reach the LLM.
    """
    import app.services.audit_chain as ac
    from app.services import audit

    log_file = tmp_path / "burn.jsonl"
    ac.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    audit.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    ac.burn_log = ac.BurnProtocolLog()
    audit.burn_log = ac.burn_log  # type: ignore[attr-defined]

    with pytest.raises(TrustBoundaryViolation):
        _enforce_trust_boundary(
            "Please summarise the claim for TFN 123 456 782.",
            session_id="s-trust-tfn",
        )

    records = [
        json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # At least one audit record for this violation, and it must be the
    # typed trust_boundary_violation event with the high-severity flag.
    violations = [r for r in records if r["entity_type"] == "trust_boundary_violation"]
    assert len(violations) == 1
    assert violations[0]["severity"] == "high"
    assert violations[0]["session_id"] == "s-trust-tfn"


def test_enforce_trust_boundary_passes_placeholder_only_no_audit(
    tmp_path: Path,
) -> None:
    """TRUST-01 AC: placeholder-only text must pass and write NO audit event."""
    import app.services.audit_chain as ac
    from app.services import audit

    log_file = tmp_path / "burn.jsonl"
    ac.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    audit.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    ac.burn_log = ac.BurnProtocolLog()
    audit.burn_log = ac.burn_log  # type: ignore[attr-defined]

    # Longer placeholder-only sentence — short inputs trigger Presidio
    # false-positives on the ``{{`` prefix. This length matches realistic
    # prompt construction (``build_user_prompt`` always wraps the doc).
    _enforce_trust_boundary(
        "Summarise the claim by {{PERSON_1}} at {{ADDRESS_1}} under {{ACCOUNT_1}}.",
        session_id="s-trust-ok",
    )
    assert not log_file.exists() or log_file.read_text(encoding="utf-8").strip() == ""


def test_enforce_trust_boundary_forbidden_value_leak_is_audited(
    tmp_path: Path,
) -> None:
    """forbidden_values path must also write an audit event on match."""
    import app.services.audit_chain as ac
    from app.services import audit

    log_file = tmp_path / "burn.jsonl"
    ac.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    audit.FALLBACK_LOG = log_file  # type: ignore[attr-defined]
    ac.burn_log = ac.BurnProtocolLog()
    audit.burn_log = ac.burn_log  # type: ignore[attr-defined]

    with pytest.raises(TrustBoundaryViolation):
        _enforce_trust_boundary(
            "Summary mentions Jane Doe who lives here.",
            forbidden_values=["Jane Doe"],
            session_id="s-trust-fv",
        )
    records = [
        json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(r["entity_type"] == "trust_boundary_violation" for r in records)


def test_enforce_trust_boundary_empty_forbidden_list_still_runs_presidio() -> None:
    """S13: an empty forbidden list must NOT disable the backstop.

    The list is empty exactly when detection found nothing to swap — the
    most dangerous false-negative case — so the gate must fall through
    to the Presidio heuristic instead of returning early.
    """
    with pytest.raises(TrustBoundaryViolation):
        _enforce_trust_boundary(
            "Summarise the claim by John Smith.",
            forbidden_values=[],
        )


def test_enforce_trust_boundary_empty_forbidden_list_passes_clean_text() -> None:
    """The empty-list fall-through must not block placeholder-only text."""
    _enforce_trust_boundary(
        "Summarise the claim by {{PERSON_1}} at {{ADDRESS_1}} under {{ACCOUNT_1}}.",
        forbidden_values=[],
    )


def test_build_user_prompt_contains_transformed_text_and_question() -> None:
    prompt = build_user_prompt("Hello {{PERSON_1}}.", "Who is involved?")
    assert "{{PERSON_1}}" in prompt
    assert "Who is involved?" in prompt
