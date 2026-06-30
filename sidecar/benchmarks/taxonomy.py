"""Map each dataset's label vocabulary onto the Cloak entity taxonomy.

Cloak business types (see app/services/detector.py ``_TYPE_MAP``):
  person, email, phone, address, account, tax_id, business_id,
  organization, health_id, identifier, date_of_birth, currency_amount,
  percentage

A label that maps to ``None`` is outside the targeted taxonomy and is excluded
from gold (so unsupported categories neither help nor hurt the score).
"""

from __future__ import annotations

# AI4Privacy PII-masking-200k label set (uppercase, no BIO prefix).
_AI4PRIVACY = {
    "FIRSTNAME": "person",
    "LASTNAME": "person",
    "MIDDLENAME": "person",
    "PREFIX": "person",
    "NAME": "person",
    "USERNAME": "person",
    "EMAIL": "email",
    "PHONENUMBER": "phone",
    "PHONEIMEI": "identifier",
    "STREET": "address",
    "STREETADDRESS": "address",
    "SECONDARYADDRESS": "address",
    "BUILDINGNUMBER": "address",
    "CITY": "address",
    "STATE": "address",
    "COUNTY": "address",
    "ZIPCODE": "address",
    "ZIP": "address",
    "NEARBYGPSCOORDINATE": "address",
    "SSN": "tax_id",
    "VEHICLEVIN": "identifier",
    "VEHICLEVRM": "identifier",
    "ACCOUNTNUMBER": "account",
    "ACCOUNTNAME": "account",
    "CREDITCARDNUMBER": "account",
    "CREDITCARDCVV": "account",
    "IBAN": "account",
    "BIC": "account",
    "MASKEDNUMBER": "account",
    "CURRENCY": "currency_amount",
    "CURRENCYSYMBOL": "currency_amount",
    "AMOUNT": "currency_amount",
    "COMPANYNAME": "organization",
    "JOBTITLE": None,
    "DOB": "date_of_birth",
    "DATE": "date_of_birth",
    "AGE": None,
}

# CoNLL-2003 named-entity tags.
_CONLL = {
    "PER": "person",
    "ORG": "organization",
    "LOC": "address",
    "MISC": None,
}

# Microsoft Presidio entity names.
_PRESIDIO = {
    "PERSON": "person",
    "EMAIL_ADDRESS": "email",
    "PHONE_NUMBER": "phone",
    "LOCATION": "address",
    "US_SSN": "tax_id",
    "US_ITIN": "tax_id",
    "US_BANK_NUMBER": "account",
    "CREDIT_CARD": "account",
    "IBAN_CODE": "account",
    "ORGANIZATION": "organization",
    "DATE_TIME": "date_of_birth",
    "AU_TFN": "tax_id",
    "AU_ABN": "business_id",
    "AU_ACN": "business_id",
    "AU_MEDICARE": "health_id",
    "MEDICAL_LICENSE": "health_id",
    "US_DRIVER_LICENSE": "identifier",
    "US_PASSPORT": "identifier",
    "UK_NHS": "health_id",
}

# i2b2 / n2c2 clinical de-identification PHI categories.
_I2B2 = {
    "PATIENT": "person",
    "DOCTOR": "person",
    "USERNAME": "person",
    "HOSPITAL": "organization",
    "ORGANIZATION": "organization",
    "STREET": "address",
    "CITY": "address",
    "STATE": "address",
    "ZIP": "address",
    "LOCATION-OTHER": "address",
    "PHONE": "phone",
    "FAX": "phone",
    "EMAIL": "email",
    "MEDICALRECORD": "health_id",
    "IDNUM": "identifier",
    "DEVICE": "identifier",
    "HEALTHPLAN": "health_id",
    "SSN": "tax_id",
    "DATE": "date_of_birth",
    "AGE": None,
    "PROFESSION": None,
}

_DATASETS = {
    "ai4privacy": _AI4PRIVACY,
    "conll2003": _CONLL,
    "presidio": _PRESIDIO,
    "i2b2": _I2B2,
}


def map_label(dataset: str, label: str) -> str | None:
    """Map a dataset label to a Cloak entity type, or ``None`` if unsupported."""
    table = _DATASETS.get(dataset)
    if table is None:
        raise KeyError(f"Unknown dataset taxonomy: {dataset}")
    return table.get(label.strip().upper())


def supported_datasets() -> list[str]:
    return sorted(_DATASETS)


def relevant_types(dataset: str) -> set[str]:
    """Cloak types this dataset actually annotates.

    Predictions of any other type are ignored during scoring (not counted as
    false positives), since the dataset does not label those categories — the
    standard fair-comparison practice across heterogeneous PII datasets.
    """
    table = _DATASETS.get(dataset)
    if table is None:
        raise KeyError(f"Unknown dataset taxonomy: {dataset}")
    return {value for value in table.values() if value is not None}
