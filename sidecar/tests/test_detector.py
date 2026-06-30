from app.services.detector import contains_pii, detect


def test_detect_finds_email() -> None:
    dets = detect("Contact me at john.smith@example.com for details.")
    assert any(d.entity_type == "email" for d in dets)


def test_detect_finds_credit_card_style_account() -> None:
    dets = detect("Account number: 1234-5678-9012-3456.")
    assert any(d.entity_type == "account" for d in dets)


def test_detect_finds_person() -> None:
    dets = detect("The claim was submitted by John Smith on Tuesday.")
    assert any(d.entity_type == "person" for d in dets)


def test_detect_finds_au_address() -> None:
    dets = detect("She lives at 14 Smith Street, Sydney NSW 2000.")
    assert any(d.entity_type == "address" for d in dets)


def test_detect_spaced_letters_name_with_nickname() -> None:
    # Letterhead-style name: letter-spaced, all caps, parenthesised nickname.
    dets = detect("Signed by N I C O L E ( N I C K Y ) F L E U R E N on Tuesday.")
    assert any(d.entity_type == "person" for d in dets), dets
    hit = next(d for d in dets if d.entity_type == "person")
    assert "N I C O L E" in hit.text
    assert "F L E U R E N" in hit.text


def test_detect_spaced_letters_name_single_run() -> None:
    dets = detect("Filed under N I C O L E on behalf of the claimant.")
    assert any(d.entity_type == "person" for d in dets), dets


def test_detect_empty_returns_empty() -> None:
    assert detect("") == []


def test_contains_pii_true_for_sensitive_text() -> None:
    assert contains_pii("john.smith@example.com is my email")


def test_contains_pii_false_for_neutral_text() -> None:
    assert not contains_pii("Summarise the document and highlight any payment terms.")
