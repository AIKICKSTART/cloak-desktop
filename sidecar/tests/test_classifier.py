from app.services.classifier import (
    DocumentClassifier,
    SecurityLevel,
    classify_inventory,
)


# ---------- text-based classifier (ported unchanged) ----------


def test_text_classifier_detects_tfn_as_confidential() -> None:
    c = DocumentClassifier()
    # 2+ CONFIDENTIAL indicators required.
    text = "Please provide your tax file number (TFN) and medicare number."
    assert c.classify(text) == SecurityLevel.CONFIDENTIAL


def test_text_classifier_detects_classified_as_restricted() -> None:
    c = DocumentClassifier()
    assert c.classify("This file is CLASSIFIED.") == SecurityLevel.RESTRICTED


def test_text_classifier_internal_for_benign_content() -> None:
    c = DocumentClassifier()
    assert c.classify("Team offsite agenda.") == SecurityLevel.INTERNAL


def test_text_classifier_escalates_on_filename_hint() -> None:
    c = DocumentClassifier()
    assert c.classify("", filename="salary-review.pdf") == SecurityLevel.CONFIDENTIAL


# ---------- inventory-based classifier (demo helper) ----------


def test_inventory_confidential_when_high_severity_present() -> None:
    level, high = classify_inventory(["tax_id", "person"])
    assert level == SecurityLevel.CONFIDENTIAL
    assert high == 1


def test_inventory_restricted_on_document_label() -> None:
    level, _ = classify_inventory(
        ["person"], text_hint="CABINET IN CONFIDENCE — do not distribute."
    )
    assert level == SecurityLevel.RESTRICTED


def test_inventory_internal_for_single_medium_entity() -> None:
    level, high = classify_inventory(["person"])
    assert level == SecurityLevel.INTERNAL
    assert high == 0


def test_inventory_confidential_for_two_medium_entities() -> None:
    level, _ = classify_inventory(["person", "email"])
    assert level == SecurityLevel.CONFIDENTIAL


def test_inventory_public_for_empty_list() -> None:
    level, _ = classify_inventory([])
    assert level == SecurityLevel.PUBLIC


def test_inventory_counts_high_severity_correctly() -> None:
    level, high = classify_inventory(["tax_id", "ssn", "account", "person"])
    assert level == SecurityLevel.CONFIDENTIAL
    assert high == 3


def test_inventory_filename_hint_escalates() -> None:
    level, _ = classify_inventory([], filename="medical-history.pdf")
    assert level == SecurityLevel.CONFIDENTIAL
