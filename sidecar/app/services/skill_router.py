"""Skill routing for the Cloak chat agent.

The pi-openai-proxy serves the cloud model over plain OpenAI
``/v1/chat/completions`` — it doesn't run pi's agent loop, so pi's
``--skill`` mechanism doesn't fire for chat. To get expert-system
behaviour for domain-specific document review, we load the matching
SKILL.md file into the **system prompt** at request time.

Routing key: the session's demo slug (when launched from the demo
library) or an auto-detected category from the transformed text.

Skill bundles live in ``sidecar/skills/<name>/SKILL.md``. A bundle's
``references/`` subfolder (if present) is not injected — it's
primarily for deep pi-CLI use where the agent can grep references.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from app.session import Session

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

# Demo slug → skill bundle name. Unmapped slugs get no skill (default
# Cloak system prompt only). A document's primary domain wins: HR
# Onboarding → Australian HR; Legal Matter → Australian Legal;
# Insurance Claim → Australian Insurance; Patient Intake → Medical.
# Loan Assessment defaults to generic legal (contract review).
SLUG_TO_SKILL: dict[str, str] = {
    "hr_onboarding":    "australian-hr",
    "legal_matter":     "australian-legal",
    "insurance_claim":  "australian-insurance",
    "patient_intake":   "australian-medical",
    "loan_assessment":  "australian-legal",
    "rental_agreement": "australian-legal",
}

# Keywords for auto-detection on uploaded (non-demo) documents. Scanned
# against the transformed text at lowercase, first-hit wins.
AUTO_KEYWORDS: list[tuple[str, str]] = [
    # Legal & contracts
    ("australian-legal",    "fair work act"),
    ("australian-legal",    "corporations act"),
    ("australian-legal",    "lease agreement"),
    ("australian-legal",    "share purchase"),
    ("australian-legal",    "non-disclosure"),
    ("australian-legal",    "governing law"),
    ("australian-legal",    "mediation hearing"),
    # Insurance
    ("australian-insurance", "policy holder"),
    ("australian-insurance", "claim number"),
    ("australian-insurance", "insured event"),
    ("australian-insurance", "sum insured"),
    # Medical
    ("australian-medical",   "medicare"),
    ("australian-medical",   "patient intake"),
    ("australian-medical",   "gp referral"),
    ("australian-medical",   "mbs item"),
    # HR / payroll
    ("australian-hr",        "payroll"),
    ("australian-hr",        "onboarding"),
    ("australian-hr",        "superannuation"),
    ("australian-hr",        "tfn declaration"),
]


@lru_cache(maxsize=32)
def _load_skill(name: str) -> str | None:
    path = SKILLS_DIR / name / "SKILL.md"
    if not path.is_file():
        logger.warning("skill bundle not found: %s", path)
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("failed to read %s: %s", path, exc)
        return None
    return _strip_frontmatter(text).strip()


def _strip_frontmatter(text: str) -> str:
    """Drop the leading ``---\\n...\\n---`` YAML block so the injected
    content is pure methodology — metadata is useful for pi's skill
    discovery but noise inside a system prompt."""
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end == -1:
        return text
    return text[end + 4 :].lstrip("\n")


def pick_skill_for_session(session: Session) -> str | None:
    """Return the skill bundle name that best fits this session.

    1. Exact match on ``session.demo_slug``
    2. Keyword scan on the transformed text
    3. ``None`` if nothing matches — chat falls back to default prompt.
    """
    slug = getattr(session, "demo_slug", None)
    if slug and slug in SLUG_TO_SKILL:
        return SLUG_TO_SKILL[slug]

    haystack = (session.transformed_text or "").lower()
    if not haystack:
        return None
    for skill, kw in AUTO_KEYWORDS:
        if kw in haystack:
            return skill
    return None


def skill_prompt_for_session(session: Session) -> str | None:
    """High-level helper — the string that should be prepended to
    ``SYSTEM_PROMPT`` (or ``None`` if no skill applies)."""
    name = pick_skill_for_session(session)
    if name is None:
        return None
    body = _load_skill(name)
    if not body:
        return None
    # A single eyebrow header so the model knows this is a routed
    # domain expert-system block, not generic chat instructions.
    return (
        f"# Domain skill: {name}\n"
        "You are reasoning inside the following expert-system frame. "
        "The rules and methodology below take precedence over your "
        "defaults whenever they conflict, EXCEPT that the Cloak "
        "verbatim-echo rules (for PII-tokens) always apply.\n\n"
        f"{body}\n\n"
        "# End domain skill\n"
    )


def list_available_skills() -> list[str]:
    """Enumerate skill bundle names present on disk. Used by a future
    admin endpoint / logging only."""
    if not SKILLS_DIR.is_dir():
        return []
    return sorted(
        p.name for p in SKILLS_DIR.iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    )
