"""PC-3 — RFC reserved-namespace pinning for email / URL / IP.

Policy: synthetic twins in email/URL/IP classes MUST resolve inside
namespaces that IANA reserves for documentation and examples, so the
synthetic can never collide with a real mailbox, site, or host.

* Email and URL host → RFC 2606 reserved second-level domains
  (``example.com``, ``example.net``, ``example.org``), or the reserved
  TLDs ``.test`` / ``.example`` / ``.invalid`` / ``.localhost``.
* IPv4 → RFC 5737 documentation blocks
  (``192.0.2.0/24``, ``198.51.100.0/24``, ``203.0.113.0/24``).
* IPv6 → RFC 3849 documentation prefix ``2001:db8::/32``.

The pre-PC-3 ``legacy_faker._email`` explicitly *rejected* the reserved
namespace and swapped in gmail.com / outlook.com / icloud.com — the
exact inversion of this policy. ``_identifier`` shape-preserved IPv4
dotted quads and URLs verbatim, which meant a randomised ``10.0.0.5``
could emerge as another routable-looking address. These tests pin the
corrected behaviour.
"""

from __future__ import annotations

import re
from random import Random

from faker import Faker

from app.services.entity_generators import GeneratorContext
from app.services.entity_generators.legacy_faker import for_type


_RFC2606_DOMAIN_SUFFIXES = (
    "example.com",
    "example.net",
    "example.org",
    ".example",
    ".test",
    ".invalid",
    ".localhost",
)


_ISP_DOMAINS_THAT_MUST_NEVER_APPEAR = (
    "gmail.com",
    "outlook.com",
    "icloud.com",
    "yahoo.com",
    "yahoo.com.au",
    "bigpond.com",
    "hotmail.com",
    "protonmail.com",
    "fastmail.com",
)


# RFC 5737 test-net blocks, exhaustive.
_RFC5737_BLOCK_RE = re.compile(
    r"^(?:192\.0\.2\.\d{1,3}|198\.51\.100\.\d{1,3}|203\.0\.113\.\d{1,3})$"
)


def _ctx(seed: int = 0) -> GeneratorContext:
    return GeneratorContext(
        session_id=f"pc3-{seed}",
        faker=Faker(),
        rng=Random(seed),
    )


def _email_domain(s: str) -> str:
    _, _, domain = s.partition("@")
    return domain.lower()


def _in_reserved_domain(domain: str) -> bool:
    lower = domain.lower()
    return any(
        lower == suffix.lstrip(".")
        or lower.endswith(suffix.lstrip("."))
        or lower.endswith(suffix)
        for suffix in _RFC2606_DOMAIN_SUFFIXES
    )


# --------------------------------------------------------------------------- #
# Email → RFC 2606                                                            #
# --------------------------------------------------------------------------- #


def test_email_domain_always_lands_in_rfc2606_reserved_namespace() -> None:
    gen = for_type("email")
    for seed in range(200):
        out = gen("email", "alice@someisp.com.au", _ctx(seed))
        assert "@" in out
        domain = _email_domain(out)
        assert _in_reserved_domain(domain), (
            f"seed={seed} emitted real-looking domain: {domain!r}"
        )


def test_email_never_emits_real_isp_domains() -> None:
    gen = for_type("email")
    forbidden = set(_ISP_DOMAINS_THAT_MUST_NEVER_APPEAR)
    for seed in range(200):
        out = gen("email", "alice@gmail.com", _ctx(seed))
        domain = _email_domain(out)
        assert domain not in forbidden, (
            f"seed={seed} emitted ISP domain {domain!r} — would collide "
            f"with real mailboxes"
        )


def test_email_pin_holds_even_when_input_already_reserved() -> None:
    """Inverts the old ``bad = any(... in domain)`` branch: if the
    original was already ``example.com``, the synthetic must STAY in
    the reserved namespace, not get promoted to gmail."""
    gen = for_type("email")
    for seed in range(50):
        out = gen("email", "alice@example.com", _ctx(seed))
        assert _in_reserved_domain(_email_domain(out))


# --------------------------------------------------------------------------- #
# IPv4 → RFC 5737                                                             #
# --------------------------------------------------------------------------- #


def test_ipv4_identifier_pinned_to_rfc5737_test_net_blocks() -> None:
    gen = for_type("identifier")
    for seed in range(200):
        out = gen("identifier", "10.0.0.5", _ctx(seed))
        assert _RFC5737_BLOCK_RE.match(out), (
            f"seed={seed} emitted non-test-net IPv4: {out!r}"
        )


def test_ipv4_identifier_covers_real_looking_originals() -> None:
    gen = for_type("identifier")
    for original in ("8.8.8.8", "1.1.1.1", "172.16.0.1", "192.168.1.1"):
        out = gen("identifier", original, _ctx(7))
        assert _RFC5737_BLOCK_RE.match(out), (
            f"original {original!r} produced {out!r} — must land in RFC 5737"
        )


# --------------------------------------------------------------------------- #
# IPv6 → RFC 3849                                                             #
# --------------------------------------------------------------------------- #


def test_ipv6_identifier_pinned_to_rfc3849_doc_prefix() -> None:
    gen = for_type("identifier")
    for seed in range(100):
        out = gen("identifier", "2606:4700:4700::1111", _ctx(seed))
        assert out.lower().startswith("2001:db8"), (
            f"seed={seed} emitted non-RFC-3849 IPv6: {out!r}"
        )


# --------------------------------------------------------------------------- #
# URL → RFC 2606                                                              #
# --------------------------------------------------------------------------- #


def test_url_identifier_host_lands_in_rfc2606_reserved() -> None:
    gen = for_type("identifier")
    originals = (
        "https://my-bank.com.au/login",
        "http://admin.internal.corp",
        "www.acme-widgets.co",
    )
    for original in originals:
        out = gen("identifier", original, _ctx(0))
        # Extract host portion (strip scheme, strip path)
        host = out.lower()
        if host.startswith("https://"):
            host = host[len("https://"):]
        elif host.startswith("http://"):
            host = host[len("http://"):]
        host = host.split("/", 1)[0]
        assert _in_reserved_domain(host), (
            f"URL {original!r} produced host {host!r} — must land in RFC 2606"
        )
