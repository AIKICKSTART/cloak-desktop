"""Regex patterns for PII detection across Five Eyes regions (AU, US, UK, CA, NZ)."""

from __future__ import annotations

import re


COMMON_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b"),
    # Credit card: BIN/IIN-validated per-network prefixes + Luhn in _detect_layer1.
    # Visa=4, MC=51-55/2221-2720, Amex=34/37, Discover=6011/65/644-649,
    # Diners=300-305/36/38, JCB=35.
    # v28: tightened from [3-6] start to per-network BIN prefixes to reduce FPs
    # on random 16-digit numbers that happen to pass Luhn (~10% do).
    "CREDIT_CARD": re.compile(
        r"\b(?:"
        # Visa: 4xxx (13 or 16 digits, grouped or raw)
        r"4\d{3}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|4\d{12}(?:\d{3})?"
        # MasterCard: 51-55 or 2221-2720 (16 digits)
        r"|5[1-5]\d{2}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|(?:222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|5[1-5]\d{14}"
        r"|(?:222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)\d{12}"
        # Amex: 34/37 (15 digits, 4-6-5 grouping)
        r"|3[47]\d{2}[\s-]?\d{6}[\s-]?\d{5}"
        r"|3[47]\d{13}"
        # Discover: 6011/65/644-649 (16 digits)
        r"|(?:6011|65\d{2}|64[4-9]\d)[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|(?:6011|65\d{2}|64[4-9]\d)\d{12}"
        # Diners Club: 300-305/36/38 (14 digits)
        r"|3(?:0[0-5]|[68]\d)\d[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{2}"
        r"|3(?:0[0-5]|[68]\d)\d{11}"
        # v33r: Diners Club International 16-digit (co-branded with Discover)
        r"|3(?:0[0-5]|[68]\d)\d{2}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|3(?:0[0-5]|[68]\d)\d{13}"
        # JCB: 35 (16 digits)
        r"|35\d{2}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}"
        r"|35\d{14}"
        r")\b"
    ),
    # v35: Context-anchored CC — catches any 13-19 digit number near CC keywords.
    # Handles synthetic CCs that fail BIN/Luhn validation but appear in CC context.
    # Multilingual keywords for AI4Privacy's multilingual corpus.
    # v42: Added card expense/on file labels; widened to 0-word gap for "label: number".
    "CREDIT_CARD__CONTEXT": re.compile(
        r"(?:(?:credit\s*card|debit\s*card|card\s*number|company\s*card|corporate\s*card|"
        r"card\s*(?:expense|on\s*file|detail)|"                   # expense/on-file labels
        r"carte\s*(?:de\s*cr[ée]dit|bancaire|visa|mastercard)|"  # French
        r"Kreditkarte|Kartennummer|"                              # German
        r"carta\s*di\s*credito|numero\s*(?:di\s*)?carta|"         # Italian
        r"tarjeta\s*de\s*cr[ée]dito|n[úu]mero\s*de\s*tarjeta|"  # Spanish
        r"cart[ãa]o\s*de\s*cr[ée]dito|"                          # Portuguese
        r"(?:visa|mastercard|amex|jcb|diners)\s*(?:card)?)"
        # v38: Widened from 5→10 intervening words for broader context coverage
        r"(?:\s+\S+){0,10}\s+[([\u201C]?)"
        r"(\d[\d\s-]{11,22}\d)\b",
        re.IGNORECASE,
    ),
    # v42: Bare Visa-BIN credit card with space/dash separators — catches 4xxx cards
    # formatted as XXXX XXXX XXXX XXXX or XXXX-XXXX-XXXX-XXXX without Luhn validation.
    # Uses capture group so it's treated as a sub-pattern (0.65 score, no Luhn check).
    # This fills the gap where BIN is correct (Visa 4xxx) but checksum is synthetic.
    "CREDIT_CARD__VISA_FMT": re.compile(
        r"\b(4\d{3}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4})\b"
    ),
    # v38: JSON/structured field anchored credit card detection
    # Catches "credit_card": "4111111111111111", "card_number": "value"
    "CREDIT_CARD__JSON": re.compile(
        r'["\']?(?:credit_card|card_number|credit_card_number|'
        r'debit_card|payment_card|cc_number|card_no)'
        r'["\']?\s*[:=]\s*["\']?'
        r"(\d[\d\s-]{11,22}\d)",
        re.IGNORECASE,
    ),
    # v38: Markdown/field-label credit card
    "CREDIT_CARD__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:Credit\s*Card|Card\s*(?:No\.?|Number|#)?|Debit\s*Card|Payment\s*Card)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"(\d[\d\s-]{11,22}\d)\b",
        re.IGNORECASE,
    ),
    # Validate each octet as 0-255 to avoid false positives on version
    # strings like "999.0.0.1" or sequences like "1.2.3.456".
    "IP_ADDRESS": re.compile(
        r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}"
        r"(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"
    ),
    # Full IPv6 (8 groups) or compressed IPv6 with :: (at least 3 explicit hex
    # groups total) to avoid FPs on time-colon patterns like "12:34:56".
    # v42: rewrote to cover all compressed forms including N+::+M where N+M >= 3,
    # fe80:: link-local without %interface suffix, and fd/2xxx prefixed addresses.
    "IPV6_ADDRESS": re.compile(
        r"\b(?:"
        # Full form: 8 groups of hex
        r"(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}"
        r"|"
        # Compressed N::M forms — enumerate by left-side count (most specific first)
        # 6 left + :: + 1 right
        r"(?:[0-9a-fA-F]{1,4}:){6}:[0-9a-fA-F]{1,4}"
        r"|"
        # 5 left + :: + 1-2 right
        r"(?:[0-9a-fA-F]{1,4}:){5}(?::[0-9a-fA-F]{1,4}){1,2}"
        r"|"
        # 4 left + :: + 1-3 right
        r"(?:[0-9a-fA-F]{1,4}:){4}(?::[0-9a-fA-F]{1,4}){1,3}"
        r"|"
        # 3 left + :: + 1-4 right
        r"(?:[0-9a-fA-F]{1,4}:){3}(?::[0-9a-fA-F]{1,4}){1,4}"
        r"|"
        # 2 left + :: + 1-5 right
        r"(?:[0-9a-fA-F]{1,4}:){2}(?::[0-9a-fA-F]{1,4}){1,5}"
        r"|"
        # 1 left + :: + 2-6 right (min 3 total explicit groups)
        r"[0-9a-fA-F]{1,4}:(?::[0-9a-fA-F]{1,4}){2,6}"
        r"|"
        # :: prefix with 3+ groups on right side (no leading groups)
        r"::(?:[0-9a-fA-F]{1,4}:){2,6}[0-9a-fA-F]{1,4}"
        r"|"
        # fe80:: link-local (with or without %interface, any trailing groups)
        r"[Ff][Ee]80::(?:[0-9a-fA-F]{1,4}:){0,4}[0-9a-fA-F]{1,4}"
        r"(?:%[0-9a-zA-Z]+)?"
        r"|"
        # Well-known prefixes: fd (ULA) with :: + trailing groups
        r"[Ff][Dd][0-9a-fA-F]{2}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}::"
        r"(?:[0-9a-fA-F]{1,4}:){0,3}[0-9a-fA-F]{1,4}"
        r")\b",
    ),
    # Two patterns combined:
    # 1. Basic auth: https://user:pass@host
    # 2. Credential params: ?password=, &token=, etc.
    "URL_WITH_AUTH": re.compile(
        r"https?://[^:\s]+:[^@\s]+@[^\s]+"       # user:pass@host
        r"|https?://[^\s]+(?:password|token|key|secret|api_key)=[^\s&]+",  # credential params
        re.IGNORECASE,
    ),
    # Context-anchored: require DOB/birth/born keyword within 120 chars before
    # the date to avoid matching policy dates, invoice dates, and generic timestamps.
    # Capture group 1 isolates the date value from the keyword prefix.
    # v25: extended context window 60->120, added multilingual anchors + text-month formats.
    "DATE_OF_BIRTH": re.compile(
        r"(?:date\s+of\s+birth|DOB|d\.o\.b|born|birth\s*(?:date|day)|"
        r"age\s*[:=]"  # v12: "Age:" field label often precedes DOB
        # v25: multilingual birth keywords (French, German, Italian, Spanish)
        r"|date\s+de\s+naissance|naissance|Geburtsdatum|geboren|Geburtstag"
        r"|data\s+di\s+nascita|nascita|compleanno"
        r"|fecha\s+de\s+nacimiento|nacimiento|cumplea[ñn]os"
        r"|anniversaire"
        r")"
        r"[\s\S]{0,120}?"
        r"("
        # ISO 8601: YYYY-MM-DDTHH:MM:SS[.fractional][Z]
        r"\d{4}[/-]\d{1,2}[/-]\d{1,2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?"
        r"|"
        # v28: DD.MM.YYYY / DD/MM/YYYY / DD-MM-YYYY with optional time (European dot format)
        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)?"
        r"|"
        # YYYY-MM-DD or YYYY.MM.DD (bare ISO/European date without time)
        r"\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}"
        r"|"
        # DD Mon YYYY [HH:MM:SS] or Day, DD Mon YYYY [HH:MM:SS] (RFC 2822-like)
        r"(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+)?"
        r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}"
        r"(?:\s+\d{2}:\d{2}:\d{2})?"
        r"|"
        # v25: Month DD, YYYY (e.g. "February 9, 1948")
        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{1,2},?\s+\d{4}"
        r"|"
        # v25: DDth Month [YYYY] — ordinal day with text month (e.g. "19th January")
        r"\d{1,2}(?:st|nd|rd|th)\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)"
        r"(?:\s+\d{4})?"
        r"|"
        # v28: Abbreviated month with dots: DD. Mon. YYYY or DD Mon., YYYY
        r"\d{1,2}\.?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?,?\s+\d{4}"
        r")",
        re.IGNORECASE,
    ),
    # v24: Bare ISO 8601 datetime as DOB — context-anchored to birth/DOB field names
    # in structured data (JSON keys, CSV headers, etc.)
    # This catches "date_of_birth": "1987-09-17T04:57:21" patterns.
    # Leading ["'] is optional to handle JSON quoted keys.
    # v26: also matches bare ISO date without time (YYYY-MM-DD).
    "DATE_OF_BIRTH__ISO": re.compile(
        r"[\"']?"
        r"(?:date_of_birth|birth_date|dob|birthdate|born_on|born_date)"
        r"[\"']?"
        r"\s*[:=]\s*[\"']?"
        r"(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)?)",
        re.IGNORECASE,
    ),
    # v26: Markdown bold / field-label anchored DOB
    # Catches: **Date of Birth:** 1987-09-17, DOB: 1987-09-17, **DOB:** 12.03.1985
    # v28: expanded date formats — DD.MM.YYYY (European), text-month, ordinal
    "DATE_OF_BIRTH__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:Date\s+of\s+Birth|DOB|Birth\s*(?:date|day)|D\.O\.B)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"("
        # ISO/European: YYYY-MM-DD, YYYY.MM.DD, DD/MM/YYYY, DD.MM.YYYY
        r"\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)?"
        r"|"
        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
        r"|"
        # Text-month: 15 March 1990, March 15, 1990
        r"\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}"
        r"|"
        r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4}"
        r")",
        re.IGNORECASE,
    ),
    # v28: DOB with extended context window (200 chars) for structured/tabular documents.
    # Catches DOBs where field label (e.g. table header "Date of Birth") is far from value.
    # Uses stricter date formats (must look like a plausible DOB: year 1900-2025).
    "DATE_OF_BIRTH__EXTENDED": re.compile(
        r"(?:date\s+of\s+birth|DOB|d\.o\.b|birth\s*(?:date|day)|"
        r"date\s+de\s+naissance|Geburtsdatum|data\s+di\s+nascita|"
        r"fecha\s+de\s+nacimiento)"
        r"[\s\S]{0,200}?"
        r"("
        # ISO with plausible birth year: 19XX or 200X or 201X or 202X
        r"(?:19\d{2}|20[0-2]\d)[/.\-]\d{1,2}[/.\-]\d{1,2}"
        r"|"
        # DD/MM/YYYY with plausible birth year
        r"\d{1,2}[/.\-]\d{1,2}[/.\-](?:19\d{2}|20[0-2]\d)"
        r"|"
        # DD/MM/YY (2-digit year)
        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2}"
        r"|"
        # Text-month formats
        r"\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}"
        r"|"
        r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4}"
        r")",
        re.IGNORECASE,
    ),
    # v38: Broader DOB pattern — catches dates near birthday/age keywords in natural text.
    # Wider context window (250 chars) and broader keyword set for multilingual corpora.
    "DATE_OF_BIRTH__BROAD": re.compile(
        r"(?:birthday|birth\s*day|"
        r"compleanno|anniversaire|cumplea[ñn]os|"  # IT/FR/ES
        r"anivers[áa]rio|"                          # PT
        r"Geburtstag|"                              # DE
        r"age\s*(?:is|was|:)|"                      # age context
        r"aged?\s+\d{1,3}\s*(?:years?|yrs?)|"      # "aged 45 years"
        r"(?:\bage\b)\s*[:=]\s*\d{1,3}"            # "age: 45" or "age=45"
        r")"
        r"[\s\S]{0,250}?"
        r"("
        r"\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}"
        r"|"
        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
        r"|"
        r"\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}"
        r"|"
        r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+\d{4}"
        r")",
        re.IGNORECASE,
    ),
    # v38: Reverse DOB — date appears BEFORE the keyword (e.g., "1990-05-12 (date of birth)")
    "DATE_OF_BIRTH__REVERSE": re.compile(
        r"("
        r"\d{4}[/.\-]\d{1,2}[/.\-]\d{1,2}"
        r"|"
        r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
        r")"
        r"\s*(?:\(|\[)?\s*"
        r"(?:date\s+of\s+birth|DOB|d\.o\.b|birth\s*(?:date|day)|"
        r"date\s+de\s+naissance|Geburtsdatum|data\s+di\s+nascita|"
        r"fecha\s+de\s+nacimiento)",
        re.IGNORECASE,
    ),
    # Context-anchored: requires either a preceding salary/financial keyword
    # (within ~80 chars) or a trailing qualifier (per annum, p.a., etc.).
    # Prevents bare dollar amounts like "$50,000" in policy text
    # ("fraud threshold of $50,000") from being swapped as salary.
    "SALARY": re.compile(
        # Alt 1: preceding context keyword + dollar amount (group 1)
        # Narrowed: removed generic terms (paid, payout, amount:, charges:, balance:,
        # rent:, benefit:, covered:, fees:, debt, grant) that cause FPs in policy text.
        r"(?:"
        # Salary/compensation terms (high precision)
        r"salary|salaries|wage|wages|compensation|remuneration|"
        r"income|earnings|package|base\s+pay|take[- ]home|hourly\s+rate|"
        r"annual\s+(?:salary|pay|income|package)|"
        # Multi-word financial labels (high precision, colon-terminated)
        r"total\s*(?:due|charges?|charge)\s*:|"
        # Multi-word financial amounts
        r"claim\s+amount|requested\s+amount|"
        r"estimated\s+(?:damage|repair\s+cost|replacement\s+cost)|"
        r"purchase\s+price|contract\s+(?:value|ceiling)|loan\s+amount|"
        r"invoice\s+(?:amount|total)|"
        # v41: Multi-word qualified terms (safe from policy-text FPs)
        # NOTE: "billing/disputed/debit amount" are in SALARY__FIELD (colon-required)
        # to avoid FPs like "excess billing amount was $67,400".
        r"leave\s+(?:balance|payout)|outstanding\s+(?:balance|salary)|"
        r"(?:overpayment|garnishment)\s+amount|"
        r"cash\s+transaction(?:\s+amount)?|"
        r"(?:medicare|fund|insurance|monthly)\s+benefit|benefits\s+at\s+issue|"
        r"est\.?\s+(?:cost|damage|loss)|coverage(?:\s+amount)?|not[- ]to[- ]exceed|"
        r"(?:cad|usd|aud|nzd|gbp|eur)\s+equivalent|"
        # v41b: additional multi-word financial terms
        r"(?:estimated|damage)\s+(?:loss|damage|cost|value|estimate)|"
        r"trading\s+profits?|corporation\s+tax|"
        r"(?:annual|estimated)\s+pension|"
        r"(?:lost|accrued)\s+wages|weekly\s+rent|"
        # NOTE: "billing/disputed/debit/transfer amount" moved to SALARY__FIELD
        # (colon-required) — too FP-prone as bare keywords in policy text.
        r"fine\s+amount|"
        r"vat\s+(?:due|reclaimed|to\s+pay)|total\s+sales|"
        r"fixed\s+price|penalty\s+(?:notices?|amount)|maintenance\s+fee|"
        # Single-word financial terms (specific enough)
        r"premium|deductible|copay|mortgage|"
        r"stipend|allowance|bonus|commission|turnover"
        r")"
        r"[\s\S]{0,60}?"
        r"([\$\u00a3][\d,]{4,}(?:\.\d{2})?)"
        r"|"
        # Alt 2: dollar amount + mandatory trailing qualifier
        r"([\$\u00a3][\d,]+(?:\.\d{2})?)\s*"
        # Optional currency code suffix before qualifier
        r"(?:(?:NZD|CAD|AUD|GBP|USD|EUR)\s+)?"
        r"(?:per\s+annum|p\.?a\.?|per\s+year|per\s+month|p\.?m\.?|per\s+week)"
        r"|"
        # Alt 3: currency code prefix (GBP 73,000 per annum)
        r"((?:GBP|CAD|AUD|NZD|USD|EUR)\s+[\d,]{3,}(?:\.\d{2})?)\s*"
        r"(?:per\s+(?:annum|year|month|week)|p\.?a\.?|p\.?m\.?)?"
        r"|"
        # Alt 4: dollar amount + trailing currency code
        r"([\$\u00a3][\d,]{4,}(?:\.\d{2})?)\s+"
        r"(?:NZD|CAD|AUD|GBP|USD|EUR)\b"
        r"|"
        # Alt 5: dollar amount + trailing financial context
        r"([\$\u00a3][\d,]{4,}(?:\.\d{2})?)\s+(?:in\s+)?"
        r"(?:penalty|fine|settlement|claim|damage|insurance|compensation)",
        re.IGNORECASE,
    ),
    # v41b: Colon-terminated field labels — catches generic labels like "Amount:",
    # "Balance:", "Benefit:", "Salary:", "Turnover:" etc. that are too risky as
    # bare keywords but safe with the colon+currency structure.
    "SALARY__FIELD": re.compile(
        r"(?:[\w\s]{0,30}?"
        r"(?:amount|balance|payout|benefit|rent|cost|charges?|"
        r"coverage|payment|fee|disbursement|refund|ceiling|"
        r"equivalent|arrears|entitlement|subsidy|"
        # v41b: additional field labels
        r"salary|salaries|income|wages?|turnover|profits?|"
        r"tax|pension|electricity|gas|damage|loss|"
        r"fine|price|due|covered|stipend)"
        # Allow optional parenthetical qualifier like "(92 days)" or "(25%)"
        r"(?:\s*\([^)]{0,30}\))?"
        r"\s*:\s*)"
        r"([\$\u00a3][\d,]+(?:\.\d{2})?)",
        re.IGNORECASE,
    ),
    # ── Network / Device Identifiers ──────────────────────────────
    # Context-anchored MAC: require network/hardware keyword prefix (high confidence)
    "MAC_ADDRESS": re.compile(
        r"(?i:(?:MAC|hardware|ethernet|wifi|network|interface|adapter|NIC|device)"
        r"\s*(?:address|addr)?[:.\s]+)"
        r"([0-9A-Fa-f]{2}[:\-](?:[0-9A-Fa-f]{2}[:\-]){4}[0-9A-Fa-f]{2})\b",
    ),
    # NOTE: Bare MAC pattern removed — 96 FPs in Wave 1 diagnostic.
    # Context-anchored MAC_ADDRESS pattern above is sufficient for L1.
    # L2 GLiNER handles bare MACs with higher confidence.
    # v38: JSON/structured field anchored MAC address
    "MAC_ADDRESS__JSON": re.compile(
        r'["\']?(?:mac_address|mac_addr|hardware_address|physical_address|ethernet_address)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([0-9A-Fa-f]{2}[:\-](?:[0-9A-Fa-f]{2}[:\-]){4}[0-9A-Fa-f]{2})",
        re.IGNORECASE,
    ),
    # v38: Field-label MAC — "MAC Address: AA:BB:CC:DD:EE:FF"
    "MAC_ADDRESS__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:MAC\s*Address|Hardware\s*Address|Physical\s*Address)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([0-9A-Fa-f]{2}[:\-](?:[0-9A-Fa-f]{2}[:\-]){4}[0-9A-Fa-f]{2})\b",
        re.IGNORECASE,
    ),
    # UUID-style DEVICE_ID
    "DEVICE_ID": re.compile(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
    # IMEI: 15-digit device identifier with optional context
    "DEVICE_ID__IMEI": re.compile(
        r"(?:(?:IMEI|serial\s*(?:no\.?|number)?|hardware\s*id|device\s*id)"
        r"\s*[:.]?\s*)"
        r"(\d{15})\b",
        re.IGNORECASE,
    ),
    # v25: Broader context-anchored IMEI / 15-digit device IDs
    # Catches 15-digit numbers near device/equipment keywords
    "DEVICE_ID__IMEI_CTX": re.compile(
        r"(?:(?:device|equipment|phone|mobile|tablet|laptop|endpoint|"
        r"fingerprint\s+scanner|asset\s+tag|firmware|hardware|"
        r"device\s*identifier|Device\s+Identifier)"
        r"[\s\S]{0,60}?)"
        r"\b(\d{15})\b",
        re.IGNORECASE,
    ),
    # v25: JSON/structured field anchored device IDs
    "DEVICE_ID__JSON": re.compile(
        r'["\']?(?:device_id|device_identifier|device_serial|equipment_id)'
        r'["\']?\s*[:=]\s*["\']?'
        r"(\d{12,15})",
        re.IGNORECASE,
    ),
    # v25: "Device ID" / "Device Identifier" field label (bold markdown supported)
    "DEVICE_ID__FIELD": re.compile(
        r"(?:\*{0,2}Device\s+(?:ID|Identifier|Serial)\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"(\d{12,15})\b",
        re.IGNORECASE,
    ),
    # v33k: Hyphenated IMEI format (DD-DDDDDD-DDDDDD-D = 15 digits, distinctive pattern)
    "DEVICE_ID__IMEI_HYPHEN": re.compile(
        r"\b(\d{2}-\d{6}-\d{6}-\d)\b",
    ),
    # v41b: Context-anchored asset tag / device ID (alphanumeric-hyphenated)
    # Matches DEV-AU-SYD-2026-0042, WKS-IT-2797, SRV-PROD-993, ASSET-US-GOV-2026-48291
    "DEVICE_ID__ASSET": re.compile(
        r"(?i:(?:device(?:\s+id)?|appliance|workstation|asset[_\s]*(?:tag)?|"
        r"server|switch|firewall|router|node|compromised\s+device|"
        r"hardware.asset.tag|deploy.node|"
        # v41b: additional device context keywords
        r"wireless\s+ap|building\s+ap|core\s+switch|edge\s+firewall|"
        r"(?:pivoted|moved|reached)\s+(?:to\s+)?)"
        r"\s*[:=]?\s*)"
        r"([A-Z][A-Z0-9]+-(?:[A-Z0-9]+-){1,5}[A-Z0-9]+)\b",
    ),
    # v41b: Well-known device/asset tag prefixes (standalone, no context needed)
    # Catches DEV-*, WKS-*, SRV-*, FW-*, AP-*, SW-*, RTR-*, ASSET-*, NZGOV-*, HMRC-*
    "DEVICE_ID__PREFIX": re.compile(
        r"\b((?:DEV|WKS|SRV|FW|AP|SW|RTR|ASSET|NZGOV|HMRC|NCSC|CISA|CCCS|SSC)"
        r"-[A-Z0-9]+-(?:[A-Z0-9]+-)*[A-Z0-9]+)\b",
    ),
    # ── International Financial Identifiers ───────────────────────
    # IBAN: context-anchored to avoid FPs on generic alphanumeric strings.
    # IBAN check-digit validated in _detect_layer1. Capture group 1 isolates the IBAN.
    "IBAN": re.compile(
        r"(?:"
        # Context-anchored form
        r"(?:(?:IBAN|international\s+bank|bank\s+account|account\s+(?:no\.?|number))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"([A-Z]{2}\d{2}[A-Z0-9]{4}\d{7}[A-Z0-9]{0,16})"
        r"|"
        # Bare IBAN: country code + 2 check digits + 12-30 alphanumeric (total 16-34 chars)
        # Only match well-known IBAN country prefixes to avoid FP
        # v34: Added GI (Gibraltar), FO (Faroe Islands), LI (Liechtenstein), IS (Iceland),
        # EG (Egypt), SC already present, RU (Russia), SD (Sudan), SO (Somalia), WF (Wallis/Futuna)
        r"\b((?:DE|GB|FR|IT|ES|NL|BE|AT|CH|SE|NO|DK|FI|IE|PT|PL|CZ|HU|RO|BG|HR|SK|SI|LT|LV|EE|LU|MT|CY|GR|"
        r"SA|AE|QA|KW|BH|IL|TR|UA|RS|BA|ME|MK|AL|MD|GE|AM|AZ|KZ|BY|JO|LB|PS|TN|DZ|MA|MU|MG|AO|MZ|BJ|BF|"
        r"BI|CM|CV|TD|CI|DJ|GA|GL|GT|GW|HN|IR|IQ|KI|XK|MR|ML|MC|NI|NE|PK|SC|SN|SM|ST|TL|TG|VG|AD|BR|CR|DO|SV|LC|VA|"
        r"GI|FO|LI|IS|EG|RU|SD|SO|WF|CF|CG|GQ|KM|LY|NE|RW|SL|TZ|UG|ZW|"
        r"FK|MN|OM|YE)"  # v36: remaining missing IBAN country prefixes
        r"\d{2}[A-Z0-9]{10,30})\b"
        r")",
        re.IGNORECASE,
    ),
    # SWIFT/BIC: require financial context (SWIFT, BIC, bank, routing, correspondent,
    # beneficiary, wire) to avoid matching arbitrary 8-letter uppercase words.
    # Capture group 1 isolates the SWIFT code itself.
    # Narrowed keywords: removed "bank", "wire", "transfer" (too generic).
    # Keep only SWIFT/BIC-specific terms.
    "SWIFT_BIC": re.compile(
        r"(?i:(?:SWIFT|BIC|correspondent\s+bank|beneficiary\s+bank|"
        r"remittance|intermediary\s+bank))\s*(?i:code)?[:.\s]+"
        r"([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b",
    ),
    # v38: JSON/structured field anchored SWIFT/BIC
    "SWIFT_BIC__JSON": re.compile(
        r'["\']?(?:swift_bic|swift_code|bic_code|swift|bic_swift|bank_swift)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)",
        re.IGNORECASE,
    ),
    # v38: Field-label SWIFT/BIC — "SWIFT Code: ABCDEF12"
    "SWIFT_BIC__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:SWIFT\s*(?:Code|/BIC)?|BIC\s*(?:Code|/SWIFT)?)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b",
        re.IGNORECASE,
    ),
    # ── Secrets / Credentials ─────────────────────────────────────
    "API_KEY_PATTERN": re.compile(
        r"\b(?:sk|pk|api|key|token|secret)[_\-][A-Za-z0-9_\-]{20,}\b",
        re.IGNORECASE,
    ),
    # USERNAME: capture group 1 isolates the username value from the
    # keyword prefix so _detect_layer1 stores only the actual username.
    # Tightened: removed bare "user", "account", "login" which match in policy text.
    # Value must contain at least one non-alpha char (underscore, dot, digit)
    # to distinguish usernames from plain English words.
    # v43: Added "user=" (with equals sign) and "Account" for system log contexts.
    # "user=deploy_bot", "Authenticated user=svc_deploy_prod", "Account t.nguyen_admin"
    "USERNAME": re.compile(
        r"(?:(?:username|user\s*(?:name|id)|userid|logon\s*(?:id|name)|"
        r"signed\s+in\s+as|handle|screen\s*name|"
        r"alias|nick(?:name)?)"
        r"\s*[:\s=]+\s*[\"']?"
        r"|(?:user|account)\s*=\s*)"
        r"([A-Za-z0-9_.\-@]{3,30})[\"']?",
        re.IGNORECASE,
    ),
    # USERNAME @mention pattern: @handle (social media, Slack, etc.)
    # Separate pattern to avoid multi-group issues in L1 loop.
    # Requires lowercase start (social handles are almost always lowercase)
    # and excludes email-style @domain patterns and common code/config tokens.
    # _detect_layer1 will map this to USERNAME entity type.
    # v43: Allow dots in handles (@sarah.m, @mike.j) for Slack-style mentions.
    # Exclude email-style patterns (must not end with @domain or have multiple dots).
    "USERNAME__MENTION": re.compile(
        r"(?<![.\w])@([a-z][a-z0-9_.]{1,29}[a-z0-9])(?![\w@])(?!\.\w{2,})",
    ),
    # ── Organisation Name (L1 regex) ─────────────────────────────
    # Org suffix pattern: captures "Name Pty Ltd", "Corp Inc", etc.
    # Uses a lookahead-based approach: find the legal suffix, then
    # capture backwards to include the org name words.
    "ORGANISATION_NAME__SUFFIX": re.compile(
        r"\b([A-Z][A-Za-z']+(?:\s+(?:&\s+|and\s+)?[A-Z][A-Za-z']+)*\s+"
        r"(?:Pty\.?\s*Ltd\.?|Ltd\.?|Inc\.?|Corp(?:oration)?\.?|"
        r"LLC|LLP|PLC|Co\.?\s*Ltd\.?|"
        # v38: international legal suffixes for multilingual corpus
        r"GmbH|AG|SA|SRL|BV|NV|AB|AS|OY|Oy|KG|SE|"        # EU
        r"S\.?p\.?A\.?|S\.?r\.?l\.?|"                       # IT
        r"S\.?A\.?R\.?L\.?|SAS|SARL|EURL|"                  # FR
        r"S\.?L\.?|S\.?A\.?|"                                # ES
        r"Ltda\.?|LTDA\.?|"                                  # PT/BR
        r"KK|YK))"                                           # JP/TR
        r"(?=\s|,|\.|;|$)",
        re.MULTILINE,
    ),
    # v38: Context-anchored org name — catches org names near keywords like
    # "company", "employer", "organization" without requiring legal suffixes.
    "ORGANISATION_NAME__CONTEXT": re.compile(
        r"(?:(?:company|employer|organisation|organization|firm|"
        r"entreprise|Unternehmen|azienda|empresa|"             # multilingual
        r"affiliated\s+with|employed\s+(?:by|at)|works?\s+(?:at|for)|"
        r"client|vendor|supplier|contractor|subsidiary|"
        r"parent\s+company|holding\s+company)"
        r"\s*(?:name)?[:.]?\s*)"
        r"([A-Z][A-Za-z']+(?:\s+(?:&\s+|and\s+)?[A-Z][A-Za-z']+){0,5})",
        re.MULTILINE,
    ),
    # v38: Quoted org name — catches org names in quotes/brackets
    "ORGANISATION_NAME__QUOTED": re.compile(
        r'(?:(?:company|employer|organisation|organization|firm|client|vendor)'
        r'\s*(?:name)?[:.]?\s*)'
        r'["\u201C]([^"\u201D]{2,60})["\u201D]',
        re.IGNORECASE,
    ),
    # ── v12: Cross-region SSN (runs in all regions) ──────────────
    # US SSN: NNN-NN-NNNN with area/group/serial validation.
    # Added to COMMON because benchmark datasets contain US SSNs even when
    # engine runs in AU region. Format is specific enough to avoid AU FPs.
    "US_SSN": re.compile(
        r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"
    ),
    # v12: Space-separated SSN variant (NNN NN NNNN or NNN NNN NNN)
    # Context-anchored: require SSN/social security keyword
    "US_SSN__SPACED": re.compile(
        r"(?:(?:SSN|social\s+security(?:\s+number)?|SS#)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{3}\s\d{2,3}\s\d{3,4})\b",
        re.IGNORECASE,
    ),
    # v24: Cross-region UK NINO (runs in all regions) ──────────────
    # UK NINOs appear in benchmark datasets regardless of engine region.
    # Format LL DD DD DD L is specific enough to avoid FPs.
    # Main pattern: valid prefix letters per HMRC spec.
    "UK_NINO": re.compile(
        r"\b(?!BG|GB|NK|KN|TN|NT|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?"
        r"\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b",
        re.IGNORECASE,
    ),
    # v24: ZZ-prefix NINOs — used in synthetic/test data (technically reserved).
    # ZZ + 6 digits + suffix letter [A-Z], with optional spaces.
    # Suffix expanded beyond [A-D] because synthetic data uses non-standard suffixes (e.g. T).
    "UK_NINO__ZZ": re.compile(
        r"\bZZ\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-Z]\b",
        re.IGNORECASE,
    ),
    # v27: Cross-region US ZIP+4 — XXXXX-XXXX is distinctive enough to match
    # without context. Only the extended (5+4 digit, dash-separated) form.
    # Plain 5-digit ZIPs are too ambiguous without state/keyword context.
    "US_ZIP__PLUS4": re.compile(
        r"\b(\d{5}-\d{4})\b"
    ),
    # v31: Cross-region Canadian postal code — A1A 1A1 format is globally unique.
    # First letter excludes D,F,I,O,Q,U,W,Z per Canada Post spec.
    "CA_POSTAL_CODE__CROSS": re.compile(
        r"\b[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z]\s?\d[ABCEGHJ-NPRSTV-Z]\d\b"
    ),
    # v31: Cross-region generic postcode — catches numeric postcodes (3-6 digits)
    # with explicit "postcode"/"postal code"/"zip" keyword context. Covers AU, NZ,
    # US, and international numeric postal codes. Capture group isolates the code.
    "AU_POSTCODE__GENERIC": re.compile(
        r"(?:(?:postcode|post\s*code|postal\s*code|zip\s*code|zip)\s*[:.]?\s*)"
        r"(\d{3,6})\b",
        re.IGNORECASE,
    ),
    # v31: Cross-region US ZIP with state context — state abbreviation + 5-digit ZIP.
    # Only fires when a recognized US state abbreviation precedes the number.
    "US_ZIP__CONTEXT": re.compile(
        r"(?:\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|"
        r"MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|"
        r"TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\s+)"
        r"(\d{5}(?:-\d{4})?)\b",
    ),
    # v28: Context-anchored international phone — catches phones near contact keywords
    # in formats not handled by region-specific patterns (e.g., +CC XX XXXX XXXX).
    # Requires phone/contact keyword within 60 chars before the number.
    # Capture group 1 isolates the phone number from context.
    "PHONE__CONTEXT": re.compile(
        r"(?:(?:phone|mobile|cell|tel(?:ephone)?|fax|contact|call|dial|ring|"
        r"ph|direct\s+(?:line|dial)|home\s+phone|work\s+phone|"
        r"business\s+phone|emergency\s+(?:contact|phone))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\+?[(]?\d[\d\s\-().]{7,20}\d)",
        re.IGNORECASE,
    ),
    # v31: Cross-region international phone — +CC prefix is distinctive enough
    # to match without context. Catches +1, +44, +61, +64, +33, +49, +91, etc.
    # Requires country code (+1 to +999) followed by 7-14 digits with separators.
    # Excludes +0 (invalid) and requires minimum 7 digits for valid phone length.
    "PHONE__INTL": re.compile(
        r"(?<!\w)\+[1-9]\d{0,2}[-.\s]?"        # Country code: +1 to +999
        r"[(]?\d{1,4}[)]?[-.\s]?"               # Area code (optional parens)
        r"\d{2,4}[-.\s]?"                        # First digit group
        r"\d{2,4}"                               # Second digit group
        r"(?:[-.\s]?\d{1,4})?"                   # Optional additional group
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?"  # Optional extension
        r"\b"
    ),
    # v31: Cross-region NANP phone (US/CA) without +1 prefix — (XXX) XXX-XXXX
    # or XXX-XXX-XXXX or XXX.XXX.XXXX format. Area code [2-9]XX, exchange [2-9]XX.
    # This catches US/CA numbers when region is set to AU/UK/NZ.
    # Requires at least one separator (dash, dot, space) to avoid matching plain 10-digit numbers.
    "US_PHONE__CROSS": re.compile(
        r"(?<!\w)(?:\([2-9]\d{2}\)[-.\s]?|[2-9]\d{2}[-.\s])[2-9]\d{2}[-.\s]\d{4}"
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?\b",
        re.IGNORECASE,
    ),
    # v28: Credit card with BIN-specific prefixes — catches formatted cards
    # with spaces or dashes that current pattern may miss in unusual groupings.
    # Visa (4xxx), MC (51-55/2221-2720), Amex (34/37), Discover (6011/65/644-649)
    "CREDIT_CARD__FORMATTED": re.compile(
        r"\b("
        # Visa: 4xxx with space/dash separators (4-4-4-4)
        r"4\d{3}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4}"
        r"|"
        # MasterCard: 51xx-55xx with space/dash separators
        r"5[1-5]\d{2}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4}"
        r"|"
        # Amex: 34xx/37xx with space/dash separators (4-6-5)
        r"3[47]\d{2}[\s-]\d{6}[\s-]\d{5}"
        r"|"
        # Discover: 6011/65xx with space/dash separators
        r"6(?:011|5\d{2})[\s-]\d{4}[\s-]\d{4}[\s-]\d{4}"
        r")\b"
    ),
    # ── v39: Street Address — field-label, JSON, and postcode-anchored ────
    # Field-label anchored: "Address:", "Street:", "Residential Address:", etc.
    # Captures the value after the label (up to 120 chars, stopping at newline/pipe).
    # Excludes non-street address types: IP/MAC/email/bitcoin/wallet/crypto.
    "AU_ADDRESS__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:(?:Street|Mailing|Postal|Residential|Home|Business|Billing|Shipping|"
        r"Property|Service|Delivery|Physical|Permanent|Current|Present|Previous|"
        r"Correspondence|Registered|Office|Work)\s+)"
        r"Address"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([^\n|]{5,120})",
        re.IGNORECASE,
    ),
    # v39: JSON/structured field anchored street address
    # Catches "street_address": "123 Main St", "address": "742 Evergreen Terrace"
    "AU_ADDRESS__JSON": re.compile(
        r'["\']?(?:street_address|home_address|mailing_address|'
        r'residential_address|billing_address|shipping_address|'
        r'business_address|postal_address|physical_address|'
        r'address_line_?1?|address_1|addr|full_address)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([^\n\"']{5,120})",
        re.IGNORECASE,
    ),
    # v39: International street-name-first patterns (non-English address formats)
    # "Rue de la Paix 12", "Via Roma 42", "Calle Mayor 15", "Rua Augusta 200"
    # Requires known international street prefix + name + optional building number.
    "AU_ADDRESS__INTL": re.compile(
        r"\b(?:Rue|Via|Viale|Corso|Calle|Avenida|Rua|Strada|"
        r"Stra[sß]e|Strasse|Platz|Gasse|Weg|Allée|Chemin|Impasse|"
        r"Paseo|Camino|Carrera|Travessa|Alameda|"
        r"Prospekt|Ulitsa|Pereulok|Shosse|"
        r"Steeg|Gracht|Laan|Straat)"
        r"\s+(?:de\s+(?:la\s+)?|del\s+|della\s+|di\s+|du\s+|des\s+|das?\s+|dos?\s+)?"
        r"[A-Z][A-Za-z'-]+(?:\s+[A-Za-z'-]+){0,4}"
        r"(?:\s+\d{1,5}[A-Za-z]?)?",
        re.MULTILINE,
    ),
    # v39: Postcode-anchored addresses — addresses ending in known postcode formats.
    # Catches multi-part addresses where number + street + city/state + postcode
    # are concatenated. Looks for AU (4-digit), UK (A1A 1AA), or US ZIP (5-digit)
    # at the end of a comma-separated address string.
    # v43: Limit street name to max 3 words to prevent matching prose
    # like "26 of the Public Finance Act 1989" (where "Act" matches AU state ACT).
    "AU_ADDRESS__POSTCODE_TAIL": re.compile(
        r"\b\d{1,5}\s+[A-Za-z][a-z]+(?:\s+[A-Za-z][a-z]+){0,2}"
        r"(?:\s+(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Way|"
        r"Court|Ct|Place|Pl|Boulevard|Blvd|Crescent|Cres|Terrace|Tce|"
        r"Close|Cl|Circle|Cir|Parade|Pde|Highway|Hwy|Parkway|Pkwy))?"
        r"(?:,\s*[A-Za-z][A-Za-z\s]+){0,3}"
        r",?\s*(?:"
        # AU 4-digit postcode
        r"(?:NSW|VIC|QLD|SA|WA|TAS|NT|ACT)\s+\d{4}"
        r"|"
        # UK postcode: A1A 1AA or A1 1AA
        r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}"
        r"|"
        # US ZIP+4 or ZIP with state
        r"(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|"
        r"MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|"
        r"TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\s+\d{5}(?:-\d{4})?"
        r")\b",
        re.IGNORECASE,
    ),
    # ── Medical Conditions (free-text) ────────────────────────────
    # v41: Context-anchored free-text medical conditions after field labels.
    # Catches "Condition: Lower back injury", "Diagnosis: Multiple Sclerosis", etc.
    # Requires colon-terminated medical field label + capitalized text.
    # ── Person Name (context-anchored) ──────────────────────────
    # v41: Field-label-anchored person names. Catches "Full Name: Jennifer Richards",
    # "Patient Name: John Smith", "Signed by: Amanda Clarke", etc.
    # Requires colon-terminated label + 2-4 capitalized proper-noun words.
    "PERSON_NAME__FIELD": re.compile(
        r"(?i:(?:full\s+)?name|patient(?:\s+name)?|applicant(?:\s+name)?|"
        r"employee(?:\s+name)?|client(?:\s+name)?|officer(?:\s+name)?|"
        r"staff\s+member|contact(?:\s+name)?|signed\s+by|prepared\s+by|"
        r"character\s+referee|(?:reporting|processing)\s+(?:officer|analyst)|"
        r"author|respondent|complainant|witness|prosecution|"
        r"claimant|insured(?:\s+name)?|beneficiary(?:\s+name)?|"
        r"manager|supervisor|team\s+leader|director|analyst|"
        # v41b: government/institutional role labels
        r"taxpayer|member|student|policyholder|"
        r"assessor|adjudicator|investigator|registrar|"
        r"guardian|sponsor|speaker|referee|"
        r"(?:hr|compliance|case)\s+(?:officer|worker|contact)|"
        r"(?:claims?\s+)?assessor|treating\s+physician|"
        r"suspect|(?:joint\s+)?holder|employer\s+contact)"
        r"\s*:\s*"
        r"([A-Z\u00C0-\u024F][a-zA-Z\u00C0-\u024F'-]+"
        r"(?:\s+(?:[A-Z\u00C0-\u024F][a-zA-Z\u00C0-\u024F'-]+|[A-Z]\.?)){1,3})",
    ),
    # v41: Salutation-anchored person names. "Dear Jennifer Richards",
    # "Dear Mr. Smith", "Attention Dr. Clarke", "Hi John Harrison", etc.
    # Allows title prefix (Mr/Mrs/Ms/Dr/Prof) + 1-4 name words.
    # v43: Added "Hi" and "Hello" as salutation anchors (email/chat greetings).
    "PERSON_NAME__SALUTATION": re.compile(
        r"(?i:dear|hello|attention:?\s*|attn:?\s*)"
        r"\s*(?i:(?:mr|mrs|ms|dr|prof|sir|madam)\.?\s+)?"
        r"([A-Z][a-zA-Z\u00C0-\u024F'-]+"
        r"(?:\s+[A-Z][a-zA-Z\u00C0-\u024F'-]+){0,3})"
        r"|"
        # v43: "Hi FirstName LastName" — require comma/newline/period after name
        # to avoid matching "Hi Bob said" or "Hi Performance Review"
        r"(?i:hi)\s+"
        r"([A-Z][a-zA-Z\u00C0-\u024F'-]+"
        r"(?:\s+[A-Z][a-zA-Z\u00C0-\u024F'-]+){1,3})"
        r"(?=[,.\n!])",
    ),
    # ── Medical Conditions (free-text) ────────────────────────────
    # v41: Context-anchored free-text medical conditions after field labels.
    # Catches "Condition: Lower back injury", "Diagnosis: Multiple Sclerosis", etc.
    # Requires colon-terminated medical field label + capitalized text.
    "MEDICAL_INFO__FIELD": re.compile(
        r"(?:(?:medical\s+)?condition|procedure|diagnosis|diagnoses|injury|"
        r"presenting\s+complaint|chief\s+complaint|"
        r"clinical\s+(?:finding|impression|diagnosis)|"
        r"primary\s+(?:diagnosis|condition)|"
        r"medical\s+(?:history|condition|diagnosis)"
        r")\s*:\s*"
        r"([A-Z][^\n,;|]{2,50})",
        re.IGNORECASE,
    ),
    # ── v42: Workers Comp / Claim References (cross-region) ─────────
    # Moved from AU_PATTERNS to COMMON — claims appear in AU, CA, NZ templates.
    "CLAIM_NUMBER": re.compile(
        r"\b(?:WC|CL|COMP|HR-COMP|REF)[-\s]?\d{4}[-\s]?\d{2,6}\b",
        re.IGNORECASE,
    ),
    # v42: Context-anchored claim/reference number — catches claim/reference
    # numbers with arbitrary prefixes near keyword context.
    # Handles "Claim Number: XYZ-2026-12345", "ACC Claim Reference: CL-2024-5485"
    "CLAIM_NUMBER__CTX": re.compile(
        r"(?:(?:claim|reference|case)\s*(?:no\.?|number|#|ref(?:erence)?\.?)?\s*[:.]?\s*)"
        r"([A-Z]{1,5}[-\s]?\d{4}[-\s]?\d{2,8})\b",
        re.IGNORECASE,
    ),
    # ── v42: Canadian Business Number (cross-region) ────────────────
    # CRA Business Number: 9 digits + program identifier (RC, RP, RT, RZ) + 4 digits.
    # Context-anchored to "BN:" or "business number" to avoid FPs.
    "CA_BN": re.compile(
        r"(?:(?:BN|business\s+number|CRA\s+(?:business|registration)|"
        r"canada\s+revenue|num[ée]ro\s+d'entreprise)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{9}\s?(?:RC|RP|RT|RZ)\s?\d{4})\b",
        re.IGNORECASE,
    ),
    # v42: Bare CA BN format — 9 digits + 2-letter program code + 4 digits
    # Distinctive enough format (15 chars with RC/RP/RT/RZ embedded).
    "CA_BN__BARE": re.compile(
        r"\b(\d{9}(?:RC|RP|RT|RZ)\d{4})\b",
    ),
}

# Australian-specific regex patterns -- comprehensive for APS manager context.
# Patterns are grouped by category. Each is tested against raw document text.
# NOTE: AU_TFN and AU_ACN share the same surface regex (\d{3}\s?\d{3}\s?\d{3}).
# They are disambiguated by check-digit validation in _detect_layer1().
AU_PATTERNS: dict[str, re.Pattern[str]] = {
    # ── Government Identifiers ────────────────────────────────────
    # AU TFN: 9 digits (NNN NNN NNN). Context-anchored + check-digit validated.
    # Bare 9-digit match is too broad — add tax/TFN keyword prefix.
    # Capture group 1 isolates the TFN value.
    "AU_TFN": re.compile(
        r"(?:(?:TFN|tax\s*file\s*(?:number|no\.?|#)|tax\s*(?:number|no\.?))"
        r"\s*(?:no\.?|number|#)?\s*(?:is\s+)?[:.]?\s*)"
        r"(\d{3}\s?\d{3}\s?\d{3})\b",
        re.IGNORECASE,
    ),
    # AU ABN: 11 digits — context-anchored. Check-digit validated in _detect_layer1.
    # Capture group 1 isolates the ABN value.
    "AU_ABN": re.compile(
        r"(?:(?:ABN|australian\s+business\s*(?:number|no\.?)|"
        r"business\s+(?:number|no\.?|registration))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{2}\s?\d{3}\s?\d{3}\s?\d{3})\b",
        re.IGNORECASE,
    ),
    # AU ACN: 9 digits — context-anchored to avoid FPs on arbitrary 9-digit numbers.
    # Check-digit validated in _detect_layer1. Capture group 1 isolates the ACN.
    "AU_ACN": re.compile(
        r"(?:(?:ACN|company\s+number|australian\s+company\s*(?:number|no\.?)|"
        r"ASIC\s*(?:no\.?|number|#))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{3}\s?\d{3}\s?\d{3})\b",
        re.IGNORECASE,
    ),
    "AU_MEDICARE": re.compile(r"\b[2-6]\d{3}\s?\d{5}\s?\d{1}\b"),
    # Context-anchored Medicare: requires "Medicare" keyword within proximity.
    # Bypasses check-digit validation — strong keyword context is sufficient signal.
    # Captures the full 10-11 digit number (with optional spaces/hyphens).
    "AU_MEDICARE__CTX": re.compile(
        r"(?:(?:medicare)\s*(?:no\.?|number|card|#)?\s*[:.]?\s*)"
        r"([2-6]\d{3}[\s-]?\d{5}[\s-]?\d{1,2})\b",
        re.IGNORECASE,
    ),
    # Context-anchored: require driver/licence keyword to avoid FPs on product
    # codes, model numbers, and generic alphanumeric references.
    # Capture group accepts the three real-world AU licence shapes:
    #   • Pure digits 6–10 chars — NSW (8–10), QLD (8–9), WA/SA/TAS/ACT/NT (8).
    #   • 4 digits + 2 letters — VIC alternate format.
    #   • 1–2 letters + 5–8 digits — historical letter-prefixed (still in the wild).
    # No checksum — no public algorithm for AU driver's licences. Context word
    # (handled by the prefix assertion) is the integrity signal (DET-10).
    "AU_DRIVERS_LICENSE": re.compile(
        r"(?:(?:driver'?s?\s*licen[sc]e|driving\s*licen[sc]e|DL|RMS|RTA|"
        r"VicRoads|TMR|DoT|licence\s*(?:no\.?|number|#))"
        r"\s*(?:no\.?|number|num|#|id)?\s*[:.]?\s*)"
        r"(\d{4}[A-Z]{2}|[A-Z]{1,2}\d{5,8}|\d{6,10})\b",
        re.IGNORECASE,
    ),
    # Context-anchored: require "passport" keyword within 40 chars to avoid
    # false positives on driver's license numbers sharing the same [A-Z]\d{7} format.
    # DFAT avoids I/O/Q/S in passport prefixes to reduce 0/1/5 confusion — the
    # letter class below excludes those four (DET-11).
    "AU_PASSPORT": re.compile(
        r"(?:(?:passport)\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"([A-HJ-NPRT-Z][A-HJ-NPRT-Z]?\d{7})\b",
        re.IGNORECASE,
    ),
    # Centrelink Reference Number: 9 digits + letter, context-anchored.
    # Capture group 1 isolates the CRN value.
    "AU_CRN": re.compile(
        r"(?:(?:CRN|centrelink|customer\s+reference|reference\s+number)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{3}\s?\d{3}\s?\d{3}[A-Z])\b",
        re.IGNORECASE,
    ),

    # ── Contact Information ───────────────────────────────────────
    # Use (?<!\w) instead of \b at start because + is non-word
    # v28: added dash/dot separators for formatted AU numbers (+61-2-1234-5678)
    # AU landline: +61 [2-4|7-8] or 0[2-4|7-8] with optional parens around the
    # single-digit area code ("(02) 9876 5432" is the dominant print format)
    # DET-12.
    "AU_PHONE": re.compile(
        r"(?<!\w)(?:\+61[-.\s]?[2-478]|\(0[2-478]\)|0[-.\s]?[2-478])"
        r"[-.\s]?\d{4}[-.\s]?\d{4}\b"
    ),
    "AU_MOBILE": re.compile(r"(?<!\w)(?:(?:\+61|0)[-.\s]?4)\d{2}[-.\s]?\d{3}[-.\s]?\d{3}\b"),
    # AU freecall / local-rate: 13 NN NN (6 digits), 1300 NNN NNN, 1800 NNN NNN.
    # These are business numbers but appear in customer-service correspondence
    # and should land in the ledger so policy can decide visibility (DET-12).
    "AU_FREECALL": re.compile(
        r"(?<!\w)(?:1(?:300|800)[-.\s]?\d{3}[-.\s]?\d{3}|13[-.\s]?\d{2}[-.\s]?\d{2})\b"
    ),

    # ── Financial ─────────────────────────────────────────────────
    # BSB: Require banking context within 40 chars before the number to suppress
    # false positives on arbitrary NNN-NNN sequences.  Capture group 1 isolates
    # the BSB value itself.
    "BSB": re.compile(
        r"(?:(?:BSB|bank|branch|account|acc\.?|deposit|transfer|payment)\s*[:.]?\s*)"
        r"([0-7]\d{2}-\d{3})\b",
        re.IGNORECASE,
    ),
    # Capture group 1 isolates the digit value from the required context
    # prefix so _detect_layer1 stores only the account number itself.
    # Expanded anchors: deposit, transfer, sort code, bank details, beneficiary,
    # direct debit, credit to, savings, cheque/checking, routing.
    "BANK_ACCOUNT": re.compile(
        r"(?:(?:account|acc\.?\s*(?:no|num|number|#)?|BSB|"
        r"deposit\s*(?:to|into|account)?|transfer\s*(?:to|from|account)?|"
        r"sort\s*code|bank\s*(?:details?|account)|beneficiary|"
        r"direct\s*debit|credit\s*(?:to|into)|savings|"
        r"cheque|checking|routing|"
        # v38: expanded multilingual bank keywords
        r"konto|kontonummer|"                              # DE
        r"compte|num[ée]ro\s+de\s+compte|"                 # FR
        r"conto|numero\s+(?:di\s+)?conto|"                 # IT
        r"cuenta|n[úu]mero\s+de\s+cuenta|"                 # ES
        r"conta|n[úu]mero\s+(?:da?\s+)?conta|"             # PT
        r"rekening|rekeningnummer|"                         # NL
        r"bank\s*number|transit\s*(?:no|number)?)\s*[:.]?\s*)"
        # v38: expanded from 6-10 to 5-18 digits to catch longer account numbers
        r"(\d[\d\s-]{3,20}\d)\b",
        re.IGNORECASE,
    ),
    # v38: JSON/structured field anchored bank account
    "BANK_ACCOUNT__JSON": re.compile(
        r'["\']?(?:bank_account|account_number|account_no|bank_number|'
        r'bank_account_number|deposit_account|savings_account|checking_account)'
        r'["\']?\s*[:=]\s*["\']?'
        r"(\d[\d\s-]{3,20}\d)",
        re.IGNORECASE,
    ),
    # v38: Markdown/field-label bank account
    "BANK_ACCOUNT__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:Account\s*(?:No\.?|Number|#)?|Bank\s*Account|"
        r"Account\s+Details?|BSB\s+(?:and\s+)?Account)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"(\d[\d\s-]{3,20}\d)\b",
        re.IGNORECASE,
    ),

    # ── Addresses & Location ──────────────────────────────────────
    # Require either the word "postcode" or a state/territory abbreviation
    # immediately before the 4-digit code to avoid false positives on years,
    # prices, and arbitrary 4-digit sequences.  Capture group 1 returns only
    # the digits so _detect_layer1 stores a clean value.
    # v31: Added re.IGNORECASE so "Postcode: 2984" matches (was case-sensitive bug)
    # v43: Tightened ACT matching to require ALL-CAPS "ACT" (not "Act").
    # Split into two patterns: one for state abbreviations (case-insensitive
    # except ACT), one for postcode/post code keyword.
    # This prevents "Corporations Act 2001" matching as "ACT 2001".
    "AU_POSTCODE": re.compile(
        r"(?:(?i:postcode|post\s*code)\s*[:.]?\s*"
        r"|(?:NSW|VIC|QLD|SA|WA|TAS|NT)\s+"
        # ACT must be uppercase only — case-sensitive match via [A][C][T]
        # instead of relying on (?<![a-z]) which doesn't catch "Act"
        r"|(?<![a-zA-Z])ACT(?![a-z])\s+)"
        r"((?:0[289]\d{2}|[1-9]\d{3}))\b",
    ),
    # Case-sensitive: require proper-case street name (not lowercase policy text).
    # Street suffix part uses (?i:...) for case-insensitive keyword matching.
    # v27: expanded street suffixes (Faker-style: Branch, Canyon, Valley, etc.),
    # allow comma after building number, allow single-char directional prefixes,
    # allow 1-char minimum street name words.
    "AU_ADDRESS": re.compile(
        r"(?<!\$)\b\d{1,5}"                       # Building number (no dollar prefix)
        r"(?:,?\s+)"                                # Space or comma-space after number
        r"(?:[NSEW]\.?\s+)?"                        # Optional directional (N, S, E, W)
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+"       # Street name (proper case)
        r"(?i:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Crescent|Cres|Court|Ct|"
        r"Place|Pl|Lane|Ln|Way|Parade|Pde|Terrace|Tce|Boulevard|Bvd|Circuit|Cct|"
        # v27: Faker-style / international street suffixes
        r"Branch|Canyon|Valley|Summit|Spurs|Mews|Forge|Mountain|Burgs|"
        r"Close|Cl|Gardens|Gdns|Hill|Hills|Park|Ridge|View|Trail|Path|"
        r"Run|Pass|Crossing|Glen|Heights|Cove|Point|Square|Loop|"
        r"Alley|Dale|Grove|Landing|Springs|Falls|Harbor|Station|Hollow|"
        r"Manor|Meadow|Meadows|Pines|Flat|Flats|Green|Island|"
        r"Lock|Locks|Mall|Mills|Pike|Plaza|Row|Shoal|Shore|Shores|"
        r"Trace|Track|Tunnel|Turnpike|Village|Walk|Byway|Highway|Hwy)"
        r"(?:,?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)?",
    ),
    # v39: Case-insensitive address variant — catches "3 Henry groves",
    # "9 Paul Bend", "4 Georgina forge", "832 Thomas roads".
    # AI4Privacy Faker-generated addresses often have lowercase suffixes.
    # Uses IGNORECASE flag for the entire pattern (less strict than AU_ADDRESS).
    # Still requires digit prefix to anchor — this is the key precision guard.
    # v43b: Limit street name to max 2 words (was 3). Real street names
    # are 1-2 words ("Main", "Rose Loop", "Crystal Rise"). 3-word
    # sequences like "Census collection district" + "cove" are prose FPs.
    # The optional directional prefix (N/S/E/W) handles "N Main Street".
    "AU_ADDRESS__ICASE": re.compile(
        r"(?<!\$)\b\d{1,5}"                            # Building number (no dollar prefix)
        r"(?:,?\s+)"                                     # Space or comma-space after number
        r"(?:[NSEW]\.?\s+)?"                             # Optional directional (N, S, E, W)
        r"[A-Za-z][a-z]+(?:\s+[A-Za-z][a-z]+){0,1}\s+"  # Street name (max 2 words)
        r"(?:Streets|Street|St|Roads|Road|Rd|Avenue|Ave|Drives|Drive|Dr|Crescent|Cres|Court|Ct|"
        r"Place|Pl|Lane|Ln|Way|Parade|Pde|Terrace|Tce|Boulevard|Bvd|Circuit|Cct|"
        r"Branch|Canyon|Spurs|Mews|Forges|Forge|Burgs|"
        r"Close|Cl|Gardens|Gdns|Trail|Path|"
        r"Run|Pass|Crossing|Glen|Heights|Cove|Loop|"
        r"Alley|Dale|Groves|Grove|Harbor|Hollow|"
        r"Meadow|Meadows|Pines|Flat|Flats|"
        r"Lock|Locks|Mills|Pike|Plaza|Row|Shoal|Shore|Shores|"
        r"Traces|Trace|Track|Tunnel|Turnpike|Walk|Byway|Highway|Hwy|"
        # v39: International street suffixes for multilingual corpora
        r"Strada|Rue|Stra[sß]e|Strasse|Calle|Rua|Via|Viale|Corso|"
        r"Platz|Gasse|Weg|Steeg|Gracht|Laan|Straat|"
        r"Allée|Chemin|Impasse|Passage|"
        r"Avenida|Paseo|Camino|Carrera|"
        r"Ruela|Travessa|Alameda|"
        r"Prospekt|Ulitsa|Pereulok|Shosse|"
        r"Bend|Bends|Circle|Circles|Cir|"
        r"Parkway|Pkwy|Expressway|Expy|Freeway|Fwy)"
        r"(?:,?\s+[A-Za-z][a-z]+(?:\s+[A-Za-z][a-z]+)*)?",
        re.IGNORECASE,
    ),
    # v27: Apt/Suite/Unit secondary address pattern
    # Catches standalone secondary address components: "Apt. 219", "Suite 508"
    # Context-anchored: require address-like context within 120 chars
    "AU_ADDRESS__SECONDARY": re.compile(
        r"(?:(?:address|street|road|rd|avenue|ave|drive|dr|lane|ln|"
        r"located|reside|deliver|ship|mail|building|floor)"
        r"[\s\S]{0,120}?)"
        r"\b((?:Apt|Suite|Unit|Ste|Fl(?:oor)?)\.?\s*#?\s*\d{1,5}[A-Z]?)\b",
        re.IGNORECASE,
    ),
    # v27: GPS coordinate pattern for NEARBYGPSCOORDINATE
    # Catches bracketed lat/lon pairs: [-68.421,-103.3449], [40.4058,-131.7235]
    "AU_ADDRESS__GPS": re.compile(
        r"\[[-]?\d{1,3}\.\d{1,6},\s*[-]?\d{1,3}\.\d{1,6}\]"
    ),
    # v39: Bare GPS coordinates (no brackets) — catches "44.829361, 34.771963",
    # "-79.586160, -21.680418", "(56.9512565, -154.695924)",
    # "84.239587 S, 145.250696 W", "13.3673585 N, -124.004859 E"
    # Require 5+ decimal places to avoid matching ML scores and financial pairs.
    # GPS coordinates in AI4Privacy always have 6-7 decimal places per axis.
    "AU_ADDRESS__GPS_BARE": re.compile(
        r"(?<!\w)"
        r"[(]?"                                          # Optional opening paren
        r"[-]?\d{1,3}\.\d{5,7}"                         # Latitude (5-7 decimal places)
        r"\s*[NSEW]?"                                    # Optional cardinal direction
        r"[,\s]+\s*"                                     # Separator (comma or space)
        r"[-]?\d{1,3}\.\d{5,7}"                         # Longitude (5-7 decimal places)
        r"\s*[NSEW]?"                                    # Optional cardinal direction
        r"[)]?"                                          # Optional closing paren
    ),
    # v27: Indian-style H.No. / House No. / Flat No. address prefix
    "AU_ADDRESS__HNO": re.compile(
        r"\b(?:H\.?\s*No\.?|House\s*No\.?|Flat\s*No\.?|Plot\s*No\.?)"
        r"\s*\d+[A-Za-z]?"
        r"(?:[,/]\s*\d+[A-Za-z]?)?"
        r"(?:\s*,?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)*",
        re.IGNORECASE,
    ),
    "PO_BOX": re.compile(
        r"\b(?:PO|P\.?O\.?)\s*Box\s+\d+",
        re.IGNORECASE,
    ),
    "AU_GPO_BOX": re.compile(
        r"\b(?:GPO|Locked)\s+(?:Box|Bag)\s+\d+",
        re.IGNORECASE,
    ),

    # ── Vehicle / Property ────────────────────────────────────────
    # Context-anchored: require vehicle/registration keyword within 80 chars
    # to suppress FPs on classification codes, section numbers, reference IDs.
    # The bare pattern [A-Z]{1,3}[\s-]\d{2,4} is too broad without context.
    # Capture group 1 isolates the rego value.
    "AU_REGO": re.compile(
        r"(?:(?:rego|registration|vehicle|plate|number\s*plate|licence\s*plate|"
        r"registered\s+(?:to|vehicle|owner)|motor\s*vehicle|car|truck|van|"
        r"fleet|VIN|reg\.?\s*(?:no\.?|number|#))"
        r"[\s\S]{0,80}?)"
        r"([A-Z]{1,3}[\s-]\d{2,4}(?:[\s-][A-Z]{1,3})?)\b",
        re.IGNORECASE,
    ),

    # ── Vehicle Identification Number (VIN) ──────────────────────
    # 17-char alphanumeric (no I, O, Q), context-anchored
    "VEHICLEVIN": re.compile(
        r"(?:(?:VIN|vehicle\s+identification|chassis)\s*(?:no\.?|number|#|:)?\s*)"
        r"([A-HJ-NPR-Z0-9]{17})\b",
        re.IGNORECASE,
    ),
    # v38: JSON/structured field anchored VIN
    "VEHICLEVIN__JSON": re.compile(
        r'["\']?(?:vin|vehicle_vin|vehicle_identification_number|chassis_number)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-HJ-NPR-Z0-9]{17})\b",
        re.IGNORECASE,
    ),
    # v38: Field-label VIN — "VIN:" or "Chassis Number:"
    "VEHICLEVIN__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:VIN|Vehicle\s+Identification\s+(?:No\.?|Number)|Chassis\s+(?:No\.?|Number))"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([A-HJ-NPR-Z0-9]{17})\b",
        re.IGNORECASE,
    ),
    # Vehicle Registration Mark (UK-style)
    "VEHICLEVRM": re.compile(
        r"(?:(?:VRM|registration\s+(?:number|mark|no\.?)|reg\s+(?:no\.?|number|mark)|plate)\s*(?::|#)?\s*)"
        r"([A-Z]{2}\d{2}\s*[A-Z]{3})\b",
        re.IGNORECASE,
    ),
    # v38: JSON/structured field anchored license plate
    "VEHICLEVRM__JSON": re.compile(
        r'["\']?(?:license_plate|licence_plate|registration_number|'
        r'vehicle_registration|number_plate|plate_number|reg_number)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z0-9][-A-Z0-9\s]{2,10}[A-Z0-9])",
        re.IGNORECASE,
    ),

    # ── Workers Comp / Claim References ───────────────────────────
    # NOTE: CLAIM_NUMBER moved to COMMON_PATTERNS (v42) — appears in AU, CA, NZ templates.

    # ── Medical Record IDs ──────────────────────────────────────
    # v12: Prefix-based medical record numbers (MRN-NNNNNN, MED+digits)
    # v26: Relaxed minimum digits from 4 to 3 (catches MRN-926, MRN-851)
    "MEDICAL_RECORD__PREFIX": re.compile(
        r"\b(MRN[-:]?\s*[A-Z]?\d{3,8})\b",
        re.IGNORECASE,
    ),
    # v26: Relaxed minimum digits from 6 to 5 (catches MED5853105, MED5446941)
    "MEDICAL_RECORD__MED": re.compile(
        r"\b(MED\d{5,10})\b",
    ),
    # v12: Context-anchored medical record (medical/clinical/patient + record/chart/case/file)
    "MEDICAL_RECORD__CONTEXT": re.compile(
        r"(?:(?:medical|clinical|patient|hospital|health)\s*"
        r"(?:record|chart|case|file|reference)\s*"
        r"(?:no\.?|numbers?|id|#)?\s*[:.]?\s*)"  # v12d: "numbers?" to handle plural
        r"((?=[A-Z0-9-]*\d)[A-Z0-9][-A-Z0-9]{4,15})\b",  # v12d: require digit in value
        re.IGNORECASE,
    ),
    # v26: Expanded context-anchored medical record IDs (Letter + 5-9 digits).
    # Extended keywords: patient ID, lab test, treatment plan, imaging, pathology,
    # pharmacovigilance, medical emergencies/coverage/services/supplies/insurance,
    # health care/plan/record, discharge, diagnosis, admitted, physician, doctor.
    # Extended context window from 80 to 120 chars. Lowered digit floor from 7 to 5.
    "MEDICAL_RECORD__ALPHADIGIT": re.compile(
        r"(?:(?:medical\s*record|medical\s*records|clinical\s*data|subject|"
        r"prescription\s+for|medical\s+duties|insurance\s+covered\s+under|"
        r"patient\s*(?:id|data|record|information|name)?|"
        r"MRN|lab\s*test|treatment\s*plan|imaging|pathology|"
        r"pharmacovigilance|medical\s+emergenc|medical\s+coverage|"
        r"medical\s+services|medical\s+supplies|medical\s+facility|"
        r"medical\s+insurance|health\s*(?:care|plan|record)|"
        r"discharge|diagnosis|admitted|physician|doctor)"
        r"[\s\S]{0,120}?)"
        r"\b([A-Z]\d{5,9})\b",
        re.IGNORECASE,
    ),
    # v25: Broader medical record context — catches letter+digits IDs near
    # Medical Record Number label (handles plurals, markdown bold, etc.)
    "MEDICAL_RECORD__MRNLABEL": re.compile(
        r"(?:\*{0,2}Medical\s+Record\s+(?:Number|No\.?|#)\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([A-Z]\d{5,9})\b",
        re.IGNORECASE,
    ),
    # v26: JSON/structured field anchored medical records — includes camelCase
    # variants (medicalRecordNumber, patientId) common in API payloads.
    "MEDICAL_RECORD__JSON": re.compile(
        r'["\']?(?:medicalRecordNumber|medical_record_number|medicalRecord|'
        r'patient_id|patientId|medical_record|mrn|med_record)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z0-9][-A-Z0-9]{3,15})",
        re.IGNORECASE,
    ),
    # v26: List continuation — catches the SECOND MRN/MED value in comma/and lists.
    # E.g. "MRN-958704 and MRN-552655" or "MED95305512 and MED81322534".
    # Without this, the first value is caught by PREFIX/MED but the second is missed
    # because the context anchor ("medical record numbers") is too far away.
    "MEDICAL_RECORD__LIST_MRN": re.compile(
        r"(?:(?:MRN[-:]?\s*\d{3,8}|MED\d{5,10})"
        r"[\s\S]{0,40}?)"
        r"\b(MRN[-:]?\s*\d{3,8}|MED\d{5,10})\b",
        re.IGNORECASE,
    ),
    # v26: List continuation for Letter+digit IDs — catches the second alphanumeric
    # medical record after a known MRN/MED prefix value in the same list.
    # E.g. "MED16413602 and E2817936" or "MRN-12345, V4887573".
    # Only anchors on MRN/MED prefixes (not bare Letter+digits) to avoid FPs
    # on generic product codes like "A1234567 and B7654321".
    "MEDICAL_RECORD__LIST_ALPHA": re.compile(
        r"(?:(?:MRN[-:]?\s*\d{3,8}|MED\d{5,10})"
        r"[\s,;/|&]+(?:and\s+)?)"
        r"([A-Z]\d{5,9})\b",
        re.IGNORECASE,
    ),
    # v26: PII co-occurrence heuristic — Letter+digit IDs near other structured PII
    # (SSN, DOB, Employee ID, HPBN) are likely medical record numbers.
    # This catches records in structured data without explicit medical keywords.
    "MEDICAL_RECORD__PII_COOCCUR": re.compile(
        r"(?:(?:\d{3}-\d{2}-\d{4}|"           # SSN format NNN-NN-NNNN
        r"DOB[\s:]+\d|"                         # DOB label + digit
        r"Employee\s+ID[\s:]+|"                  # Employee ID label
        r"EMP\d{4,}|"                            # EMP prefix
        r"SSN[\s:]+|"                            # SSN label
        r"HPBN[-]?\d|"                           # Health Plan Beneficiary Number
        r"MED\d{5,}|"                            # MED prefix (co-occurring)
        r"MRN[-:]?\d{3,})"                       # MRN prefix (co-occurring)
        r"[\s\S]{0,80}?)"
        r"\b([A-Z]\d{5,9})\b",
        re.IGNORECASE,
    ),

    # ── Employee / Staff IDs ──────────────────────────────────────
    # Broader pattern: EMP/STAFF/ID prefix + digits, or context-anchored
    "EMPLOYEE_ID": re.compile(
        r"(?:"
        r"\b(?:EMP|STAFF|EMPL)[-\s]?\d{3,10}\b"  # Prefix-based
        r"|"
        r"(?:(?:employee|staff|worker|personnel)\s*(?:ID|id|number|no\.?|#)\s*(?::|=)?\s*)"
        r"([A-Z0-9][-A-Z0-9]{2,15})"  # Context-anchored
        r")",
        re.IGNORECASE,
    ),
    # v12: Letter-digits-letter employee IDs (V-427343-Z, A-642259-G, Jh-65529)
    "EMPLOYEE_ID__CODE": re.compile(
        r"(?:(?:employee|staff|worker|inspector|operator|technician|engineer|"
        r"agent|driver|conducted\s+by|prepared\s+by|led\s+by|oversee|supervised)"
        r"[\s\S]{0,40}?)"
        r"\b([A-Z]{1,2}-\d{4,7}(?:-[A-Z])?)\b",
        re.IGNORECASE,
    ),
    # v25: Broader employee context — catches single-letter+digits codes near
    # employment keywords (K4093327, W6026996, N906895, D2516764)
    "EMPLOYEE_ID__LETTERDIGIT": re.compile(
        r"(?:(?:employee|staff|worker|personnel|inspector|operator|technician|"
        r"engineer|agent|badge|payroll)"
        r"[\s\S]{0,40}?)"
        r"\b([A-Z]\d{5,8})\b",
        re.IGNORECASE,
    ),
    # v26: Mixed-case employee ID codes (Ye-33871, Iw-97920, Ir-82361, Gd-14702)
    # Pattern: uppercase letter + lowercase letter + dash + 3-6 digits
    # Context-anchored to employment keywords within 80 chars.
    "EMPLOYEE_ID__CASEDASH": re.compile(
        r"(?:(?:employee|staff|worker|personnel|inspector|operator|technician|"
        r"engineer|agent|badge|payroll|maintenance|aircraft|reviewed|updated|"
        r"conducted\s+by|prepared\s+by|led\s+by|oversee|supervised|"
        r"on\s+watch|assigned|responsible)"
        r"[\s\S]{0,80}?)"
        r"\b([A-Z][a-z]-\d{3,6})\b",
        re.IGNORECASE,
    ),
    # v26: Bare mixed-case employee IDs that appear as standalone identifiers
    # in structured data (CSV, tables, bullet points, bold labels).
    # Pattern: uppercase + lowercase + dash + digits, preceded by structural markers
    "EMPLOYEE_ID__CASEDASH_STRUCT": re.compile(
        r"(?:"
        r"(?:^|\n|,\s*|\|\s*|\*{2})"  # Line start, CSV comma, table pipe, bold
        r")"
        r"([A-Z][a-z]-\d{4,6})\b",
        re.MULTILINE,
    ),
    # v25: JSON/structured field anchored employee IDs
    "EMPLOYEE_ID__JSON": re.compile(
        r'["\']?(?:employee_id|emp_id|staff_id|worker_id|personnel_id)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z0-9][-A-Za-z0-9]{3,15})",
        re.IGNORECASE,
    ),
    # v25: "Employee ID:" field label with multi-value support
    # Handles markdown bold (**Employee ID:**) and plain "Employee ID:"
    "EMPLOYEE_ID__FIELD": re.compile(
        r"(?:\*{0,2}Employee\s+ID\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([A-Z][A-Za-z]{0,4}[-]?\d{4,8}(?:-[A-Z])?)",
        re.IGNORECASE,
    ),
    # v26: Employee IDs in structured text using "employee IDs" (plural) with
    # multiple IDs following — e.g. "employee IDs P4591252 and H-992756-A"
    "EMPLOYEE_ID__PLURAL": re.compile(
        r"(?:employee\s+IDs?\s+)"
        r"([A-Z][A-Za-z]?[-]?\d{4,8}(?:-[A-Z])?)"
        r"(?:\s+and\s+([A-Z][A-Za-z]?[-]?\d{4,8}(?:-[A-Z])?))?",
        re.IGNORECASE,
    ),
    "AGS_NUMBER": re.compile(  # APS Employee / AGS number
        r"\b(?:AGS|APS)[-\s]?\d{6,8}\b",
        re.IGNORECASE,
    ),

    # ── Customer / Account IDs ──────────────────────────────────
    # Context-anchored: require customer/client/account keyword
    "CUSTOMER_ID": re.compile(
        r"(?:(?:customer|client|member|subscriber|account|user)\s*"
        r"(?:ID|id|number|no\.?|#|code)\s*(?::|=)?\s*)"
        r"([A-Z0-9][-A-Z0-9]{2,20})\b",
        re.IGNORECASE,
    ),
    # v12: Prefix-based customer/account IDs (CID-NNNNNN, ECOM-NNNNNN, CUST12345678)
    # v26: Extended digit range to 10 for longer CUST codes (CUST56943136)
    "CUSTOMER_ID__PREFIX": re.compile(
        r"\b((?:CID|ECOM|CUST|ACCT)[-]?\d{4,10})\b",
        re.IGNORECASE,
    ),
    # v25: UID-prefixed unique identifiers (UID-XQ3MLGYS)
    "CUSTOMER_ID__UID": re.compile(
        r"\b(UID-[A-Z0-9]{4,12})\b",
    ),
    # v26: ID-prefix alphanumeric codes (ID0DOH8MAD2M, IDIQGFO3DQXK, ID4B3C6DXWUY)
    # Pattern: "ID" followed by 8+ uppercase alphanumeric characters.
    # These are synthetic unique identifiers commonly used as customer IDs.
    "CUSTOMER_ID__IDPREFIX": re.compile(
        r"\b(ID[A-Z0-9]{8,12})\b",
    ),
    # v26: ID-NNN-X format customer IDs (ID-914-M, ID-892-L, ID-911-T, ID-194-F)
    # Pattern: ID + dash + 2-6 digits + dash + single letter.
    "CUSTOMER_ID__IDCODE": re.compile(
        r"\b(ID-\d{2,6}-[A-Z])\b",
    ),
    # v26: Mixed-case compound customer IDs (Mx74202-O, Hv72975-Z, Al11443-Q)
    # Pattern: uppercase + lowercase + 3-8 digits + dash + uppercase letter.
    # Context-anchored to customer/business keywords within 120 chars.
    "CUSTOMER_ID__MIXEDCASE": re.compile(
        r"(?:(?:customer|client|member|account|order|policy|invoice|"
        r"refund|purchase|packing|network|node|initiated|experience|"
        r"residing|receipt|certificate|report)"
        r"[\s\S]{0,120}?)"
        r"\b([A-Z][a-z]\d{3,8}-[A-Z])\b",
        re.IGNORECASE,
    ),
    # v26: Letter + digits + mixed-case suffix (W917238-Pa, B190249-Na, B26003-Tc)
    # Pattern: uppercase letter + 4-8 digits + dash + uppercase + lowercase.
    # Context-anchored to customer/business keywords.
    "CUSTOMER_ID__LETTERSUFFIX": re.compile(
        r"(?:(?:customer|client|member|account|order|policy|invoice|"
        r"network|report|for|and|dated)"
        r"[\s\S]{0,120}?)"
        r"\b([A-Z]\d{4,8}-[A-Z][a-z])\b",
        re.IGNORECASE,
    ),
    # v26: Multi-segment customer IDs (V61-J3194-Fv, S163-L2281-Kd, A276-K1426-Mq)
    # Pattern: letter+digits - letter+digits - letter+optional_lowercase
    # Context-anchored to customer/business keywords.
    "CUSTOMER_ID__MULTISEG": re.compile(
        r"(?:(?:customer|client|member|account|order|policy|invoice|"
        r"network|report|for|and|dated)"
        r"[\s\S]{0,120}?)"
        r"\b([A-Z]\d{1,4}-[A-Z]\d{2,5}-[A-Z][a-z])\b",
        re.IGNORECASE,
    ),
    # v26: Mixed-case 2-letter prefix + dash + digits customer IDs (Uq-77965, Vh-11741)
    # Similar to employee Xx-NNNNN pattern but customer context.
    "CUSTOMER_ID__CASEDASH": re.compile(
        r"(?:(?:customer|client|member|account|order|policy|invoice|"
        r"purchase|receipt|refund|experience|initiated|residing)"
        r"[\s\S]{0,80}?)"
        r"\b([A-Z][a-z]-\d{3,6})\b",
        re.IGNORECASE,
    ),
    # v26: Single-letter + dash + 4-7 digits + dash + letter (V-100793-L, Z-619863-J)
    # These are structured customer/account reference codes.
    # Context-anchored to customer/business keywords.
    "CUSTOMER_ID__SINGLELETTERCODE": re.compile(
        r"(?:(?:customer|client|member|account|services|refund|request|"
        r"medical|policy|ID)"
        r"[\s\S]{0,80}?)"
        r"\b([A-Z]-\d{4,7}-[A-Z])\b",
        re.IGNORECASE,
    ),
    # v26: "Customer ID:" field label in structured text (markdown bold, plain)
    # Catches broad value patterns after "Customer ID:" labels
    "CUSTOMER_ID__FIELD": re.compile(
        r"(?:\*{0,2}Customer\s+ID\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([A-Z][A-Za-z0-9][-A-Za-z0-9]{2,20})",
        re.IGNORECASE,
    ),
    # v26: Customer IDs in JSON with broader field names
    # Catches "transaction_id": "C783-5708-515" and similar patterns
    "CUSTOMER_ID__JSONBROAD": re.compile(
        r'["\']?(?:transaction_id|booking_id|booking_ref|order_id|policy_number'
        r'|reference_id|ref_id|claim_id)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z0-9][-A-Za-z0-9]{3,20})",
        re.IGNORECASE,
    ),
    # v25: Broader customer context — shipment, order, insured, policy, endorsement
    # Catches IDs near business-transaction keywords that imply customer/account reference.
    "CUSTOMER_ID__TRANSACTION": re.compile(
        r"(?:(?:shipment\s*(?:id|#)|order\s*(?:no|#)|insured(?:\s*party)?|"
        r"endorsement\s*code|policy\s*number|RA\s*number|"
        r"consignee|receiver|sender|"
        r"trade\s*(?:date)?|booking\s*(?:id|ref|#)?)"
        r"\s*[:.]?\s*)"
        r"([A-Z0-9][-A-Z0-9]{3,20})\b",
        re.IGNORECASE,
    ),
    # v25: JSON/structured field anchored customer IDs
    # Catches "customer_id": "value" and "unique_identifier": "value" patterns
    "CUSTOMER_ID__JSON": re.compile(
        r'["\']?(?:customer_id|unique_identifier|customer_code|client_id|account_id)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([A-Z0-9][-A-Z0-9]{3,20})",
        re.IGNORECASE,
    ),
    # v25: C-prefix dash-separated customer IDs (C786-7721-875, C201-9716-478)
    # These appear frequently in Gretel datasets as customer account references.
    "CUSTOMER_ID__CDASH": re.compile(
        r"\b(C\d{2,4}-\d{3,4}-\d{2,4})\b",
    ),

    # ── Superannuation ────────────────────────────────────────────
    "SUPER_MEMBER_NO": re.compile(
        r"\bMember\s*(?:No\.?|Number|#)\s*[:.]?\s*\d{5,10}\b",
        re.IGNORECASE,
    ),

    # ── Cryptocurrency Addresses ──────────────────────────────────
    # Bitcoin: 1/3 (P2PKH/P2SH) or bc1 (Bech32) prefix
    # Standard P2PKH/P2SH: 25-34 body chars (26-35 total)
    # v33o: expanded to 42 body chars to catch dataset-generated longer variants
    # Base58 charset (no 0/O/I/l) at 25+ chars is distinctive enough to avoid FP
    "BITCOINADDRESS": re.compile(
        r"\b(?:[13][a-km-zA-HJ-NP-Z1-9]{25,42}|bc1[a-z0-9]{39,59})\b"
    ),
    # Ethereum: 0x prefix + 40 hex chars
    "ETHEREUMADDRESS": re.compile(
        r"\b0x[0-9a-fA-F]{40}\b"
    ),
    # Litecoin: L/M/3 prefix or ltc1 (Bech32), 26-63 chars
    "LITECOINADDRESS": re.compile(
        r"\b(?:[LM3][a-km-zA-HJ-NP-Z1-9]{26,33}|ltc1[a-z0-9]{39,59})\b"
    ),

    # ── Generic URL Detection ──────────────────────────────────────
    # Catches URLs without auth credentials (broader than URL_WITH_AUTH)
    "URL": re.compile(
        r"https?://[^\s<>\"']{5,200}"
    ),

    # ── Password / Credential Detection ────────────────────────────
    # Context-anchored: require password/pwd/passcode keyword
    "PASSWORD": re.compile(
        r"(?:(?:password|passwd|pwd|passcode|pass\s*phrase|secret|"
        # v34: Multilingual context keywords for AI4Privacy's multilingual corpus
        r"passwort|kennwort|mot\s+de\s+passe|"          # German, French
        r"contrase[ñn]a|clave|"                          # Spanish
        r"parola\s+d['']?ordine|codice\s+di\s+accesso|"  # Italian
        r"senha|palavra[- ]?passe|"                       # Portuguese
        r"credenziali|zugangsdaten|identifiant|"          # credentials (IT/DE/FR)
        # v38: Additional multilingual keywords
        r"wachtwoord|l[öo]senord|"                        # Dutch, Swedish
        r"hasło|heslo|"                                    # Polish, Czech
        r"jelszó|parool|"                                  # Hungarian, Estonian
        r"sifre|şifre|"                                    # Turkish
        r"parol[aă]|"                                      # Romanian
        r"salasana|"                                        # Finnish
        r"adgangskode|passord)"                            # Danish, Norwegian
        # v35: Expanded separators for multilingual phrases ("di accesso", "de acesso", etc.)
        r"\s*(?:is|was|:|=|-|–|—|est|ist|è|é|attuale\s+è|"
        r"di\s+accesso|de\s+acesso|de\s+acceso)?\s*)"
        r"([^\s,;]{4,50})",
        re.IGNORECASE,
    ),
    # v38: JSON/structured field anchored password detection
    # Catches "password": "value", "pwd": "value", etc.
    "PASSWORD__JSON": re.compile(
        r'["\']?(?:password|passwd|pwd|passcode|pass_phrase|secret_key|'
        r'user_password|login_password|account_password)'
        r'["\']?\s*[:=]\s*["\']?'
        r"([^\s\"',;]{4,50})",
        re.IGNORECASE,
    ),
    # v38: Markdown/field-label password — **Password:** value, Password: value
    "PASSWORD__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:Password|Passwd|Passcode|Secret|Pass\s*phrase|"
        r"Passwort|Mot\s+de\s+passe|Contrase[ñn]a|Senha)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"([^\s,;]{4,50})",
        re.IGNORECASE,
    ),
    # v38: Reverse password — value appears BEFORE the keyword
    # Catches: "xK9#mP2q (password)", "abc123 is my password"
    "PASSWORD__REVERSE": re.compile(
        r"([^\s,;]{4,50})"
        r"\s+(?:is\s+(?:my|the|your)\s+)?"
        r"(?:password|passwd|passcode|passwort|mot\s+de\s+passe|contrase[ñn]a|senha)",
        re.IGNORECASE,
    ),

    # ── CVV / Security Code ────────────────────────────────────────
    # Context-anchored: require CVV/CVC/security code keyword
    # v35: Added multilingual keywords for AI4Privacy corpus
    "CVV": re.compile(
        r"(?:(?:CVV|CVC|CCV|CVV2|CVC2|CVV-Code|"             # v36: +CCV typo, +CVV-Code German
        r"security\s*code|card\s*verification|"
        r"code\s+de\s+s[ée]curit[ée]|cryptogramme\s+visuel|" # French + cryptogramme
        r"Sicherheitscode|Kartenpr[üu]fnummer|Kreditkartencvv|" # German + compound
        r"codice\s+di\s+sicurezza|codice\s+di\s+verifica|"   # Italian + verifica
        r"c[óo]digo\s+de\s+seguridad|c[óo]digo\s+de\s+verificaci[óo]n|" # Spanish + verificación
        r"c[óo]digo\s+de\s+seguran[çc]a|c[óo]digo\s+de\s+verifica[çc][ãa]o)" # Portuguese
        r"\s*(?:is|was|:|=|#|est|ist|[èé])?\s*)"
        r"(\d{3,4})\b",
        re.IGNORECASE,
    ),

    # ── PIN / Pass Code ──────────────────────────────────────────
    # v35: Context-anchored PIN detection with multilingual keywords.
    # 3-4 digit numbers are extremely common — context is mandatory.
    # Uses keyword + up to 8 intervening words + digit capture.
    "PIN": re.compile(
        r"(?:(?:PIN|NIP|pass\s*code|passcode|access\s*code|"  # v36: +NIP (French PIN)
        # French
        r"code\s+PIN|code\s+d['\u2019]?acc[eè]s|code\s+secret|"
        r"num[ée]ro\s+d['\u2019]?identification\s+personnel|" # v36: NIP expansion
        # German
        r"Geheimzahl|Einmalpasswort|pers[öo]nliche\s+Identifikationsnummer|"
        # Italian
        r"codice\s+PIN|codice\s+di\s+accesso|codice\s+segreto|" # v36: di accesso (not sicurezza=CVV)
        # Spanish
        r"c[óo]digo\s+PIN|c[óo]digo\s+de\s+acceso|"
        # Portuguese
        r"c[óo]digo\s+PIN|c[óo]digo\s+de\s+acesso)"
        # Allow optional punctuation separator then up to 8 intervening words
        r"(?:\s*[:=,\-]\s*|\s+)"                              # v36: +comma, +dash separators
        r"(?:\S+\s+){0,8})"
        r"(\d{3,6})\b",
        re.IGNORECASE,
    ),
    # v35: Reverse PIN pattern — number appears BEFORE the keyword
    "PIN__REVERSE": re.compile(
        r"\b(\d{3,6})\s+(?:ist\s+(?:Ihr|dein|Ihre)\s+)?(?:"
        r"PIN|NIP|Einmalpasswort|Geheimzahl|"                  # v36: +NIP
        r"code\s+PIN|codice\s+PIN|c[óo]digo\s+PIN"
        r")\b",
        re.IGNORECASE,
    ),

    **COMMON_PATTERNS,
}

# ── US Patterns ──────────────────────────────────────────────────
US_PATTERNS: dict[str, re.Pattern[str]] = {
    # SSN: AAA-GG-SSSS (area 001-899 excl 666, group 01-99, serial 0001-9999)
    "US_SSN": re.compile(
        r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"
    ),
    # EIN: XX-XXXXXXX — context-anchored to avoid FPs on phone fragments,
    # reference codes, etc. Capture group 1 isolates the EIN.
    "US_EIN": re.compile(
        r"(?:(?:EIN|employer\s+identification|federal\s+(?:tax|id)|"
        r"tax\s*(?:id|identification)\s*(?:number|no\.?|#)?)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{2}-\d{7})\b",
        re.IGNORECASE,
    ),
    # ITIN: 9XX-XX-XXXX (starts with 9)
    "US_ITIN": re.compile(r"\b9\d{2}-\d{2}-\d{4}\b"),
    # US Phone: NANP-compliant — area code [2-9]XX, exchange [2-9]XX
    # Excludes invalid area codes starting with 0/1 to reduce FP.
    # v28: added optional extension suffix (ext/x/extension + digits)
    "US_PHONE": re.compile(
        r"(?<!\w)(?:\+1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s]?[2-9]\d{2}[-.\s]?\d{4}"
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?\b",
        re.IGNORECASE,
    ),
    # US ZIP: XXXXX or XXXXX-XXXX — require postal context (state abbrev,
    # keyword, or comma+space) to avoid FP on arbitrary 5-digit numbers.
    # Capture group 1 isolates the ZIP code itself.
    "US_ZIP": re.compile(
        r"(?:(?:ZIP|zip\s*code|postal\s*code|mailing)\s*[:.]?\s*"
        r"|\b(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|"
        r"MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|"
        r"TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\s+)"
        r"(\d{5}(?:-\d{4})?)\b",
        re.IGNORECASE,
    ),
    # Note: US_ZIP__PLUS4 (bare XXXXX-XXXX) is in COMMON_PATTERNS for cross-region support.
    # US Address: case-sensitive proper nouns, case-insensitive street suffixes.
    # v27: expanded street suffixes, comma tolerance, directional prefixes
    "US_ADDRESS": re.compile(
        r"(?<!\$)\b\d{1,5}"                       # Building number (no dollar prefix)
        r"(?:,?\s+)"                                # Space or comma-space
        r"(?:[NSEW]\.?\s+)?"                        # Optional directional
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+"       # Street name
        r"(?i:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Boulevard|Blvd|Lane|Ln|"
        r"Way|Court|Ct|Circle|Cir|Place|Pl|Parkway|Pkwy|"
        # v27: Faker-style / international street suffixes
        r"Branch|Canyon|Valley|Summit|Spurs|Mews|Forge|Mountain|Burgs|"
        r"Close|Cl|Gardens|Gdns|Hill|Hills|Park|Ridge|View|Trail|Path|"
        r"Run|Pass|Crossing|Glen|Heights|Cove|Point|Square|Loop|"
        r"Alley|Dale|Grove|Landing|Springs|Falls|Harbor|Station|Hollow|"
        r"Manor|Meadow|Meadows|Pines|Flat|Flats|Green|Island|"
        r"Lock|Locks|Mall|Mills|Pike|Plaza|Row|Shoal|Shore|Shores|"
        r"Trace|Track|Tunnel|Turnpike|Village|Walk|Crescent|Cres|"
        r"Terrace|Tce|Parade|Pde|Byway|Highway|Hwy)"
        r"(?:,?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)?",
    ),
    # US Driver's License: context-anchored to reduce false positives.
    # Requires "driver", "license", "licence", "DL", "DMV", or "driving" within
    # proximity before the number pattern, similar to AU_PASSPORT / UK_UTR.
    # v41: added capture group (1) around license number so engine extracts the
    # value only, not the context label. Also expanded context to accept bare
    # "License:" / "Licence:" (seen in groundtruth templates).
    "US_DRIVERS_LICENSE": re.compile(
        r"(?:(?:driver'?s?\s*licen[sc]e|driving\s*licen[sc]e|"
        r"(?:\w+\s+)?licen[sc]e|DL|DMV)"
        r"\s*(?:no\.?|number|num|#|id)?\s*[:.]?\s*)"
        r"([A-Z]\d{7,8}"                  # Generic: letter + 7-8 digits (CA, NY, etc.)
        r"|\d{9}"                          # 9-digit (SSN overlap — context-gated)
        r"|[A-Z]\d{3}-\d{4}-\d{4}"        # Letter + dash-separated 4-4-4 digits
        # v41b: Letter + dash-separated 4-5-5 digits (some states)
        r"|[A-Z]\d{4}-\d{5}-\d{5}"
        r"|[A-Z]\d{11,12}"               # FL (13 char), IL (12 char)
        r"|[A-Z]{2}\d{6,8}"              # 2-letter prefix states (WA, etc.)
        r"|\d{7,8}"                       # 7-8 digit only states (some Midwest)
        r")\b",
        re.IGNORECASE,
    ),
    # US Routing/ABA number: 9 digits with routing/ABA context
    "BSB__US_ROUTING": re.compile(
        r"(?:(?:routing|ABA|transit)\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{9})\b",
        re.IGNORECASE,
    ),
    **COMMON_PATTERNS,
}

# ── UK Patterns ──────────────────────────────────────────────────
UK_PATTERNS: dict[str, re.Pattern[str]] = {
    # NINO: 2 prefix letters + 6 digits + suffix letter
    "UK_NINO": re.compile(
        r"\b(?!BG|GB|NK|KN|TN|NT|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?"
        r"\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b",
        re.IGNORECASE,
    ),
    # NHS Number: 10 digits (with optional spaces), context-anchored to avoid
    # matching arbitrary 10-digit numbers. Check-digit validation (mod-11) also
    # registered in _CHECKDIGIT_VALIDATORS.
    "UK_NHS": re.compile(
        r"(?:(?:NHS|national\s+health|health\s+service|patient\s*(?:id|number))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{3}\s?\d{3}\s?\d{4})\b",
        re.IGNORECASE,
    ),
    # UTR: 10 digits with tax/UTR context anchor. Expanded keyword list.
    "UK_UTR": re.compile(
        r"(?:(?:UTR|unique\s+taxpayer|tax\s+reference|self[\s-]?assessment|"
        r"HMRC|tax\s+return|inland\s+revenue|taxpayer\s+ref|"
        r"SA\s+reference|self\s+employed\s+tax)\s*"
        r"(?:no\.?|number|#|ref(?:erence)?\.?)?\s*[:.]?\s*)"
        r"(\d{10})\b",
        re.IGNORECASE,
    ),
    # UTR context-anchored sub-pattern: same keywords but no checksum validation.
    # Catches synthetic/test UTR numbers that fail the modulus-11 check.
    # High-confidence because the context anchor is highly distinctive.
    "UK_UTR__CTX": re.compile(
        r"(?:(?:UTR|unique\s+taxpayer\s*reference|unique\s+taxpayer|"
        r"taxpayer\s*(?:reference|ref)|self[\s-]?assessment\s+reference)\s*"
        r"(?:no\.?|number|#|ref(?:erence)?\.?)?\s*[:.]?\s*)"
        r"(\d{10})\b",
        re.IGNORECASE,
    ),
    # v42: Markdown/field-label UTR — "**UTR:** 1234567890", "Personal UTR: 1234567890"
    "UK_UTR__FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:(?:Personal|Corporation|Company|Business|Partnership)\s+)?"
        r"(?:UTR|Tax\s+Reference)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"(\d{10})\b",
        re.IGNORECASE,
    ),
    # UK Sort Code: NN-NN-NN (6 digits separated by hyphens/spaces)
    "BSB__UK_SORT": re.compile(
        r"(?:(?:sort\s*code|s/?c)\s*[:.]?\s*)"
        r"(\d{2}[-\s]?\d{2}[-\s]?\d{2})\b",
        re.IGNORECASE,
    ),
    # v42: Markdown/field-label sort code — "**Sort Code:** 12-34-56"
    "BSB__UK_SORT_FIELD": re.compile(
        r"(?:\*{0,2}"
        r"(?:Sort\s*Code|S/?C)"
        r"\s*(?:\*{0,2}\s*[:.]|[:.])\s*\*{0,2}\s*)"
        r"(\d{2}[-\s]?\d{2}[-\s]?\d{2})\b",
        re.IGNORECASE,
    ),
    # UK Postcode
    "UK_POSTCODE": re.compile(
        r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b", re.IGNORECASE
    ),
    # UK Phone: +44 or 0 prefix
    # Use (?<!\w) instead of \b at start because + is non-word
    # v28: added dash/dot separators (common in formatted UK numbers)
    # and optional extension suffix
    "UK_PHONE": re.compile(
        r"(?<!\w)(?:(?:\+44|0)[-.\s]?\d{2,4}[-.\s]?\d{3,4}[-.\s]?\d{3,4})"
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?\b",
        re.IGNORECASE,
    ),
    # Companies House number: 8 digits or 2 letters + 6 digits.
    # Context-anchored to avoid FPs on bare 8-digit numbers (dates,
    # budget codes, phone fragments, etc.).
    "UK_COMPANIES_HOUSE": re.compile(
        r"(?:(?:Companies\s+House|company\s+(?:no\.?|number|registration)|"
        r"registered\s+(?:no\.?|number)|CRN|incorporation\s+(?:no\.?|number))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"((?:[A-Z]{2}\d{6}|\d{8}))\b",
        re.IGNORECASE,
    ),
    # v42: Broader Companies House context — catches CH numbers near
    # corporation/company/limited/registered keywords within 80 chars.
    "UK_COMPANIES_HOUSE__CTX": re.compile(
        r"(?:(?:corporation|company\s+tax|limited\s+company|"
        r"registered\s+(?:at|with)\s+Companies\s+House|"
        r"CH\s+(?:no\.?|number|registration)|"
        r"company\s+registration\s+number)"
        r"[\s\S]{0,80}?)"
        r"\b((?:[A-Z]{2}\d{6}|\d{8}))\b",
        re.IGNORECASE,
    ),
    # VAT number: GB + 9 or 12 digits
    "UK_VAT": re.compile(r"\bGB\s?\d{3}\s?\d{4}\s?\d{2}(?:\d{3})?\b"),
    # UK Address: case-sensitive proper nouns, case-insensitive street suffixes.
    # v27: expanded street suffixes, comma tolerance, directional prefixes
    "UK_ADDRESS": re.compile(
        r"(?<!\$)\b\d{1,5}"                       # Building number (no dollar prefix)
        r"(?:,?\s+)"                                # Space or comma-space
        r"(?:[NSEW]\.?\s+)?"                        # Optional directional
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+"       # Street name
        r"(?i:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|"
        r"Way|Close|Cl|Crescent|Cres|Terrace|Tce|Gardens|Gdns|"
        # v27: Faker-style / international street suffixes
        r"Branch|Canyon|Valley|Summit|Spurs|Mews|Forge|Mountain|Burgs|"
        r"Hill|Hills|Park|Ridge|View|Trail|Path|"
        r"Run|Pass|Crossing|Glen|Heights|Cove|Point|Square|Loop|"
        r"Alley|Dale|Grove|Landing|Springs|Falls|Harbor|Station|Hollow|"
        r"Manor|Meadow|Meadows|Pines|Flat|Flats|Green|Island|"
        r"Lock|Locks|Mall|Mills|Pike|Plaza|Row|Shoal|Shore|Shores|"
        r"Trace|Track|Tunnel|Turnpike|Village|Walk|Boulevard|Blvd|"
        r"Court|Ct|Place|Pl|Parade|Pde|Circuit|Cct|Byway|Highway|Hwy)"
        r"(?:,?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)?",
    ),
    # DVLA driver number: real format is 16 chars (5 surname + 6 date digits +
    # 2 initials + 1 digit + 2 alphanumeric check chars).  Also accept the
    # 18-char synthetic variant (5+6+2+3+2) used by our test generator.
    # v41b: surname field is 5 chars padded with '9' for short names (KHAN9),
    # so use [A-Z9] for the first 5 chars instead of strict [A-Z]{5}.
    "UK_DRIVERS_LICENSE": re.compile(
        r"\b[A-Z][A-Z9]{4}\d{6}[A-Z]{2}"
        r"(?:\d{3}[A-Z]{2}"      # 18-char synthetic (3 digits + 2 letters)
        r"|\d[\dA-Z]{2})"        # 16-char real DVLA (1 digit + 2 alphanumeric)
        r"\b",
        re.IGNORECASE,
    ),
    # v42: Context-anchored DVLA driver number — bypasses DOB-encoding validation.
    # Catches synthetic DVLA numbers whose embedded date digits don't follow
    # the real DVLA month/day encoding (decade+month+day vs. YYMMDD).
    # Strong keyword context (driver/licence/DVLA) is sufficient confidence signal.
    "UK_DRIVERS_LICENSE__CTX": re.compile(
        r"(?:(?:driver'?s?\s*licen[sc]e|driving\s*licen[sc]e|DVLA|"
        r"licence\s*(?:no\.?|number|#))"
        r"\s*(?:no\.?|number|num|#|id)?\s*[:.]?\s*)"
        r"([A-Z][A-Z9]{4}\d{6}[A-Z]{2}"
        r"(?:\d{3}[A-Z]{2}|\d[\dA-Z]{2}))\b",
        re.IGNORECASE,
    ),
    **COMMON_PATTERNS,
}

# ── Canada Patterns ──────────────────────────────────────────────
CA_PATTERNS: dict[str, re.Pattern[str]] = {
    # SIN: 9 digits (with optional spaces/hyphens, Luhn-validated in _detect_layer1)
    # Context-anchored to avoid FPs on arbitrary 9-digit numbers.
    # Capture group 1 isolates the SIN value.
    "CA_SIN": re.compile(
        r"(?:(?:SIN|social\s+insurance\s*(?:number|no\.?|#)|"
        r"insurance\s+number)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{3}[\s-]?\d{3}[\s-]?\d{3})\b",
        re.IGNORECASE,
    ),
    # OHIP: 10 digits + 2-letter version code
    "CA_OHIP": re.compile(r"\b\d{4}[\s-]?\d{3}[\s-]?\d{3}[\s-]?[A-Z]{2}\b"),
    # Canadian Postal Code: case-sensitive (official format is uppercase A1A 1A1).
    # Lowercase matches are too prone to FP on code identifiers.
    # v28: first letter excludes D,F,I,O,Q,U,W,Z per Canada Post spec.
    # Inner alpha positions exclude D,F,I,O,Q,U.
    "CA_POSTAL_CODE": re.compile(
        r"\b[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z]\s?\d[ABCEGHJ-NPRSTV-Z]\d\b"
    ),
    # v42: Context-anchored CA postal code — relaxed letter constraints for synthetic
    # data that uses non-standard letters (D, F, I, O, Q, U in first/inner positions).
    # Requires "Postal Code:" or similar context. Any A1A 1A1 format accepted.
    "CA_POSTAL_CODE__CTX": re.compile(
        r"(?:(?:postal\s*code|post\s*code|zip\s*code|mailing\s*code)"
        r"\s*[:.]?\s*)"
        r"([A-Z]\d[A-Z]\s?\d[A-Z]\d)\b",
        re.IGNORECASE,
    ),
    # Canadian Phone: NANP-compliant — area code [2-9]XX, exchange [2-9]XX
    # v28: added optional extension suffix
    "CA_PHONE": re.compile(
        r"(?<!\w)(?:\+1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s]?[2-9]\d{2}[-.\s]?\d{4}"
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?\b",
        re.IGNORECASE,
    ),
    # Provincial driver's license: letter + groups of digits
    "CA_DRIVERS_LICENSE": re.compile(
        r"\b[A-Z]\d{4}-\d{5}-\d{5}\b",
        re.IGNORECASE,
    ),
    # Canadian bank transit number: 5 branch + 3 institution digits
    # Context-anchored to reduce FP
    "CA_TRANSIT_NUMBER": re.compile(
        r"(?:(?:transit|routing|branch|institution|bank)\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{5}[\s-]?\d{3})\b",
        re.IGNORECASE,
    ),
    **COMMON_PATTERNS,
}

# ── NZ Patterns ──────────────────────────────────────────────────
NZ_PATTERNS: dict[str, re.Pattern[str]] = {
    # IRD Number: 8 or 9 digits, context-anchored to avoid FPs on
    # arbitrary 8-digit sequences (dates, account fragments, etc.)
    # Capture group 1 isolates the IRD number value.
    # v28: extended to match 9-digit IRDs (\d{3}-\d{3}-\d{3}) in addition to
    # 8-digit (\d{2}-\d{3}-\d{3}). Mod-11 check-digit validated in _detect_layer1.
    "NZ_IRD": re.compile(
        r"(?:(?:IRD|inland\s+revenue|tax\s*(?:number|no\.?|id|#)|"
        r"taxpayer|IR\s*(?:no\.?|number|#))"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{2,3}[\s-]?\d{3}[\s-]?\d{3})\b",
        re.IGNORECASE,
    ),
    # IRD context-anchored sub-pattern: same keywords but no Mod-11 checksum validation.
    # Catches synthetic/test IRD numbers (and hyphenated formats like XX-XXX-XXX)
    # that fail the modulus-11 check. Strong keyword anchor provides confidence.
    "NZ_IRD__CTX": re.compile(
        r"(?:(?:IRD|inland\s+revenue\s+(?:number|no\.?)|"
        r"IR\s*(?:no\.?|number|#))\s*"
        r"(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"(\d{2,3}[-\s]?\d{3}[-\s]?\d{3})\b",
        re.IGNORECASE,
    ),
    # NZ Phone: +64 or 0 prefix
    # Use (?<!\w) instead of \b at start because + is non-word
    # Allow optional space between country code and area code (+64 4 vs +644)
    # v28: added dash/dot separators and optional extension suffix
    "NZ_PHONE": re.compile(
        r"(?<!\w)(?:(?:\+64|0)[-.\s]?\d{1,2})[-.\s]?\d{3,4}[-.\s]?\d{3,4}"
        r"(?:\s*(?:ext\.?|x|extension)\s*\d{1,6})?\b",
        re.IGNORECASE,
    ),
    # NZ Postcode: 4 digits (0110-9930 valid range, anchored to address context)
    "NZ_POSTCODE": re.compile(
        r"(?:(?:postcode|post\s*code|zip)\s*:?\s*)\b\d{4}\b",
        re.IGNORECASE,
    ),
    # NZTA driver licence: 2 letters + 6 digits, context-anchored to
    # avoid FPs on reference codes, serial numbers, etc.
    "NZ_DRIVERS_LICENSE": re.compile(
        r"(?:(?:driver'?s?\s*licen[sc]e|driving\s*licen[sc]e|DL|NZTA|"
        r"licence\s*(?:no\.?|number|#))"
        r"\s*(?:no\.?|number|num|#|id)?\s*[:.]?\s*)"
        r"([A-Z]{2}\d{6})\b",
        re.IGNORECASE,
    ),
    # NZ bank account: BB-bbbb-AAAAAAA-SSS format (bank-branch-account-suffix)
    # Context-anchored to reduce FP on arbitrary digit sequences
    "NZ_BANK_ACCOUNT": re.compile(
        r"(?:(?:account|acc\.?|bank|deposit|transfer|payment)\s*[:.]?\s*)"
        r"(\d{2}[\s-]?\d{4}[\s-]?\d{7}[\s-]?\d{2,3})\b",
        re.IGNORECASE,
    ),
    # v28: NZ National Health Index (NHI) number: 3 letters + 4 digits.
    # Letters exclude I and O (ambiguous with 1 and 0).
    # Context-anchored to avoid FPs on generic alphanumeric codes.
    "NZ_NHI": re.compile(
        r"(?:(?:NHI|national\s+health\s+index|health\s+index)"
        r"\s*(?:no\.?|number|#)?\s*[:.]?\s*)"
        r"([A-HJ-NP-Z]{3}\d{4})\b",
        re.IGNORECASE,
    ),
    **COMMON_PATTERNS,
}

# Master registry: region -> pattern dict
GLOBAL_PATTERNS: dict[str, dict[str, re.Pattern[str]]] = {
    "AU": AU_PATTERNS,
    "US": US_PATTERNS,
    "UK": UK_PATTERNS,
    "CA": CA_PATTERNS,
    "NZ": NZ_PATTERNS,
}

