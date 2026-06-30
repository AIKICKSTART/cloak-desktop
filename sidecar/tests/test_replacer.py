from app.services.replacer import mask_originals, placeholder_to_value_map, replace_session
from app.session import Replacement, Segment, Session


def _make_session(*texts: str) -> Session:
    session = Session(document_id="doc_test", filename="t.pdf", pdf_bytes=b"")
    session.segments = [
        Segment(segment_id=f"seg_{i + 1}", type="paragraph", text=t)
        for i, t in enumerate(texts)
    ]
    return session


def test_replace_produces_typed_placeholder_for_person() -> None:
    session = _make_session("John Smith lodged the claim.")
    replacements, transformed = replace_session(session)
    assert "{{PERSON_1}}" in transformed
    assert "John Smith" not in transformed
    assert any(r.entity_type == "person" for r in replacements)


def test_replace_stable_mapping_within_segment() -> None:
    """AC-5: same true value in the same segment reuses its placeholder."""
    session = _make_session(
        "John Smith filed the claim. Please notify John Smith on resolution."
    )
    _, transformed = replace_session(session)
    assert transformed.count("{{PERSON_1}}") == 2
    assert "{{PERSON_2}}" not in transformed


def test_replace_stable_mapping_across_segments() -> None:
    """AC-5: same true value across multiple segments reuses its placeholder."""
    session = _make_session(
        "John Smith filed the claim.",
        "Correspondence should go to John Smith.",
    )
    _, transformed = replace_session(session)
    assert transformed.count("{{PERSON_1}}") == 2


def test_replace_different_values_get_different_placeholders() -> None:
    session = _make_session(
        "John Smith and Mary Jones are both listed on the policy."
    )
    _, transformed = replace_session(session)
    assert "{{PERSON_1}}" in transformed
    assert "{{PERSON_2}}" in transformed


def test_replace_removes_all_originals(claim_form_pdf: bytes, pii) -> None:  # type: ignore[no-untyped-def]
    from app.services.pdf_extract import extract

    session = Session(document_id="doc_fx", filename="c.pdf", pdf_bytes=claim_form_pdf)
    session.segments, session.ocr_lines = extract(claim_form_pdf)
    _, transformed = replace_session(session)
    for value in pii.all_values():
        assert value not in transformed, f"leaked: {value}"


def test_placeholder_to_value_map_is_inverse() -> None:
    session = _make_session("John Smith emailed john@example.com.")
    replace_session(session)
    mapping = placeholder_to_value_map(session)
    assert mapping["{{PERSON_1}}"] == "John Smith"
    assert any("@example.com" in v for v in mapping.values())


def _session_with_replacement(
    original: str, entity_type: str, synthetic: str | None = None,
) -> Session:
    """Build a session with one swap replacement and optional synthetic."""
    session = Session(document_id="doc_mask", filename="t.pdf", pdf_bytes=b"")
    placeholder = f"{{{{{entity_type.upper()}_1}}}}"
    session.replacements.append(
        Replacement(
            placeholder=placeholder,
            entity_type=entity_type,
            original=original,
            confidence=0.9,
            source="rule+model",
            policy="swap",
        )
    )
    if synthetic is not None:
        session.placeholder_to_synthetic[placeholder] = synthetic
    return session


def test_mask_originals_substitutes_synthetic_in_question() -> None:
    """User's question containing a raw original must not reach the LLM."""
    session = _session_with_replacement("Sydney", "address", "Lisatown NSW 2981")
    masked = mask_originals("Tell me about the Sydney office.", session)
    assert "Sydney" not in masked
    assert "Lisatown NSW 2981" in masked


def test_mask_originals_is_case_insensitive_for_word_shapes() -> None:
    session = _session_with_replacement("Sydney", "address", "Lisatown NSW 2981")
    masked = mask_originals("SYDNEY and sydney, but not SydneySteel.", session)
    # Both casings of the standalone word are replaced; the word-boundary
    # requirement means the compound "SydneySteel" is left alone.
    expected = "Lisatown NSW 2981 and Lisatown NSW 2981, but not SydneySteel."
    assert masked == expected


def test_mask_originals_falls_back_to_placeholder_without_synthetic() -> None:
    session = _session_with_replacement("Sydney", "address", synthetic=None)
    masked = mask_originals("Tell me about Sydney.", session)
    assert "{{ADDRESS_1}}" in masked
    assert "Sydney" not in masked


def test_mask_originals_literal_substring_for_non_word_values() -> None:
    """Emails / phone numbers with punctuation use literal substring match."""
    session = _session_with_replacement(
        "john@example.com", "email", "jane.doe@gmail.com",
    )
    masked = mask_originals("Forward to john@example.com please.", session)
    assert "john@example.com" not in masked
    assert "jane.doe@gmail.com" in masked


def test_mask_originals_skips_below_min_length() -> None:
    """3-char originals are too short to match safely (mirrors guard threshold)."""
    session = _session_with_replacement("Kim", "person", "Zara")
    masked = mask_originals("Kim arrived first.", session)
    # "Kim" is 3 chars — below _MASK_MIN_LEN; left alone.
    assert masked == "Kim arrived first."


def test_mask_originals_longest_first_wins() -> None:
    """Multi-word originals must not be fragmented by a shorter original."""
    session = Session(document_id="doc_long", filename="t.pdf", pdf_bytes=b"")
    session.replacements.extend([
        Replacement(
            placeholder="{{PERSON_1}}", entity_type="person",
            original="John Smith", confidence=0.9, source="rule+model",
            policy="swap",
        ),
        Replacement(
            placeholder="{{PERSON_2}}", entity_type="person",
            original="John", confidence=0.6, source="rule+model",
            policy="swap",
        ),
    ])
    session.placeholder_to_synthetic = {
        "{{PERSON_1}}": "Jane Doe",
        "{{PERSON_2}}": "Alex",
    }
    masked = mask_originals("John Smith signed.", session)
    assert masked == "Jane Doe signed."
