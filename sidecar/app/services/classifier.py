"""Document sensitivity classifier.

Classifies documents into Standard Enterprise security levels:
  - INTERNAL: General business data, no special handling needed
  - CONFIDENTIAL: Contains sensitive data (e.g. PII), requires redaction before cloud processing
  - RESTRICTED: High-value sensitive data, requires full 3-layer redaction + audit
"""

from __future__ import annotations

import logging
import re
from enum import Enum

logger = logging.getLogger(__name__)


class SecurityLevel(str, Enum):
    """Standard Enterprise security classification levels.

    Governs which ISE redaction pipeline a document must enter before
    any LLM processing or storage outside the application's trust boundary.

    ISM-0269 / ISM-0272: Data classification governs handling requirements.
    ISM-1506: Restricted data must not leave the application's trust boundary.

    Level ordering (least→most restrictive): PUBLIC < INTERNAL < CONFIDENTIAL < RESTRICTED.
    """

    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED = "RESTRICTED"


# Patterns that indicate confidential content (Global English — AU, US, UK, CA, NZ)
CONFIDENTIAL_INDICATORS = [
    # ── Australian ───────────────────────────────────────────
    re.compile(r"\btax\s*file\s*number\b", re.IGNORECASE),
    re.compile(r"\bTFN\b"),
    re.compile(r"\bABN\b"),
    re.compile(r"\bmedicare\b", re.IGNORECASE),
    re.compile(r"\bsuperannuation\b", re.IGNORECASE),
    re.compile(r"\bCentrelink\b", re.IGNORECASE),

    # ── US ───────────────────────────────────────────────────
    re.compile(r"\bsocial\s*security\s*number\b", re.IGNORECASE),
    re.compile(r"\bSSN\b"),
    re.compile(r"\bEIN\b"),
    re.compile(r"\bITIN\b"),
    re.compile(r"\bHIPAA\b", re.IGNORECASE),
    re.compile(r"\bMedicaid\b", re.IGNORECASE),
    re.compile(r"\b401\s*\(?k\)?\b", re.IGNORECASE),

    # ── UK ───────────────────────────────────────────────────
    re.compile(r"\bnational\s*insurance\s*number\b", re.IGNORECASE),
    re.compile(r"\bNINO\b"),
    re.compile(r"\bNHS\s*number\b", re.IGNORECASE),
    re.compile(r"\bHMRC\b"),
    re.compile(r"\bUTR\b"),

    # ── Canada ───────────────────────────────────────────────
    re.compile(r"\bsocial\s*insurance\s*number\b", re.IGNORECASE),
    re.compile(r"\bSIN\b"),
    re.compile(r"\bOHIP\b"),
    re.compile(r"\bPIPEDA\b", re.IGNORECASE),

    # ── NZ ───────────────────────────────────────────────────
    re.compile(r"\bIRD\s*number\b", re.IGNORECASE),

    # ── Universal ────────────────────────────────────────────
    re.compile(r"\bsalary\b", re.IGNORECASE),
    re.compile(r"\bmedical\s*record\b", re.IGNORECASE),
    re.compile(r"\bhealth\s*assessment\b", re.IGNORECASE),
    re.compile(r"\bperformance\s*review\b", re.IGNORECASE),
    re.compile(r"\bdisciplinary\b", re.IGNORECASE),
    re.compile(r"\bgrievance\b", re.IGNORECASE),
    re.compile(r"\bdate\s*of\s*birth\b", re.IGNORECASE),
    re.compile(r"\bbank\s*account\b", re.IGNORECASE),
    re.compile(r"\bpassport\b", re.IGNORECASE),
    re.compile(r"\bcredit\s*card\b", re.IGNORECASE),
    re.compile(r"\bdriver'?s?\s*licen[cs]e\b", re.IGNORECASE),
]

RESTRICTED_INDICATORS = [
    re.compile(r"\bPROTECTED\b"),
    re.compile(r"\bSECRET\b"),
    re.compile(r"\bTOP\s*SECRET\b"),
    re.compile(r"\bsecurity\s*clearance\b", re.IGNORECASE),
    re.compile(r"\bclassified\b", re.IGNORECASE),
    re.compile(r"\bnational\s*security\b", re.IGNORECASE),
    re.compile(r"\bcabinet\s*in\s*confidence\b", re.IGNORECASE),
]


class DocumentClassifier:
    """Classify documents by Standard Enterprise security levels."""

    def classify(self, text: str, filename: str = "") -> SecurityLevel:
        """Auto-classify a document based on content analysis.

        Args:
            text: Document content.
            filename: Optional filename for additional context.

        Returns:
            The detected security level.
        """
        # Check for RESTRICTED indicators first (highest level)
        restricted_hits = sum(1 for p in RESTRICTED_INDICATORS if p.search(text))
        if restricted_hits > 0:
            logger.info("Document classified as RESTRICTED (%d indicators)", restricted_hits)
            return SecurityLevel.RESTRICTED

        # Check for CONFIDENTIAL indicators
        confidential_hits = sum(1 for p in CONFIDENTIAL_INDICATORS if p.search(text))
        if confidential_hits >= 2:
            logger.info("Document classified as CONFIDENTIAL (%d indicators)", confidential_hits)
            return SecurityLevel.CONFIDENTIAL

        # Check filename hints
        lower_filename = filename.lower()
        if any(kw in lower_filename for kw in ["medical", "health", "salary", "performance", "hr"]):
            logger.info("Document classified as CONFIDENTIAL (filename indicator)")
            return SecurityLevel.CONFIDENTIAL

        logger.info("Document classified as INTERNAL")
        return SecurityLevel.INTERNAL

    def requires_redaction(self, level: SecurityLevel) -> bool:
        """Check if a security level requires the redaction pipeline."""
        return level in (SecurityLevel.CONFIDENTIAL, SecurityLevel.RESTRICTED)

    def requires_full_pipeline(self, level: SecurityLevel) -> bool:
        """Check if all 3 redaction layers should be used."""
        return level == SecurityLevel.RESTRICTED


# ---------------------------------------------------------------------------
# Demo-side helper: classify from an already-detected entity inventory rather
# than re-scanning text. Faster and consistent with what the pipeline found.
# ---------------------------------------------------------------------------

# Entity types that always escalate to CONFIDENTIAL when present.
_HIGH_SEVERITY_TYPES = {
    "tax_id",
    "ssn",
    "health_id",
    "account",
    "identifier",
}

# Entity types that are medium — presence alone doesn't escalate, but two or
# more combined does.
_MEDIUM_SEVERITY_TYPES = {
    "person",
    "email",
    "phone",
    "address",
}


def classify_inventory(
    entity_types: list[str],
    *,
    filename: str = "",
    text_hint: str = "",
) -> tuple[SecurityLevel, int]:
    """Classify a document from its detected entity inventory.

    Returns ``(level, high_severity_count)``. ``text_hint`` is optionally used
    to detect RESTRICTED labels in the document itself; pass the transformed
    or original text.
    """
    # RESTRICTED indicators can come from the filename OR embedded labels in
    # the text ("PROTECTED", "CLASSIFIED", etc.)
    haystack = f"{filename}\n{text_hint}"
    if any(p.search(haystack) for p in RESTRICTED_INDICATORS):
        high = sum(1 for t in entity_types if t in _HIGH_SEVERITY_TYPES)
        return SecurityLevel.RESTRICTED, high

    high_count = sum(1 for t in entity_types if t in _HIGH_SEVERITY_TYPES)
    medium_count = sum(1 for t in entity_types if t in _MEDIUM_SEVERITY_TYPES)

    if high_count >= 1:
        return SecurityLevel.CONFIDENTIAL, high_count
    if medium_count >= 2:
        return SecurityLevel.CONFIDENTIAL, 0

    lower_filename = filename.lower()
    if any(kw in lower_filename for kw in ("medical", "health", "salary", "performance", "hr")):
        return SecurityLevel.CONFIDENTIAL, 0

    if medium_count >= 1:
        return SecurityLevel.INTERNAL, 0

    return SecurityLevel.PUBLIC, 0
