from app.services.adobe_forms import _payload_to_fields, is_configured


def test_is_configured_false_when_env_missing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.services import adobe_forms as af

    monkeypatch.setattr(af.settings, "adobe_client_id", None)
    monkeypatch.setattr(af.settings, "adobe_client_secret", None)
    assert is_configured() is False


def test_is_configured_true_when_both_set(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.services import adobe_forms as af

    monkeypatch.setattr(af.settings, "adobe_client_id", "cid")
    monkeypatch.setattr(af.settings, "adobe_client_secret", "csec")
    assert is_configured() is True


def test_payload_to_fields_classifies_semantic_names() -> None:
    payload = {
        "claimant_name": "John Smith",
        "claimant_email": "john@example.com",
        "policy_number": "POL-1234",
    }
    fields = _payload_to_fields(payload)
    by_name = {f.name: f for f in fields}
    assert by_name["claimant_name"].entity_type == "person"
    assert by_name["claimant_email"].entity_type == "email"
    assert by_name["policy_number"].entity_type == "account"
    assert all(f.source == "adobe_export" for f in fields)


def test_payload_to_fields_falls_back_to_value_classification() -> None:
    payload = {
        "f1_01[0]": "John Smith",
        "f1_11[0]": "123-45-6789",
        "garbage": "just some narrative text",
    }
    fields = _payload_to_fields(payload)
    by_name = {f.name: f for f in fields}
    assert by_name["f1_01[0]"].entity_type == "person"
    assert by_name["f1_11[0]"].entity_type == "tax_id"
    assert "garbage" not in by_name  # no classification -> dropped


def test_payload_to_fields_flattens_lists() -> None:
    payload = {
        "address": ["14 Smith Street", "Sydney", "NSW 2000"],
    }
    fields = _payload_to_fields(payload)
    assert len(fields) == 1
    assert "Sydney" in fields[0].value


def test_payload_to_fields_skips_empty_values() -> None:
    payload = {"name": "", "email": None, "phone": "   "}
    fields = _payload_to_fields(payload)
    assert fields == []
