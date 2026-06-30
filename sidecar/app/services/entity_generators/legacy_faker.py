"""Faker-backed generators — the fallback for every entity type.

These bodies are lifted verbatim from the pre-Phase-2 ``phi_mapper``
module and wrapped in the :class:`GeneratorContext` signature. They
remain the default until a dataset-backed generator in Phases 3-6
registers itself over the top of them for a given type.

Phase 8 / PC-3 pins ``_email`` and the URL/IPv4/IPv6 shapes inside
``_identifier`` to the IANA reserved-for-documentation namespaces
(RFC 2606 for domains, RFC 5737 for IPv4, RFC 3849 for IPv6) so a
synthetic twin in any of these classes cannot collide with a real
mailbox, site, or routable host.
"""

from __future__ import annotations

import re

from app.services.entity_generators import Generator, GeneratorContext


_RFC2606_DOMAINS = ("example.com", "example.net", "example.org")

# RFC 5737 documentation blocks. Each tuple is the first three octets
# of a /24 reserved for examples. The fourth octet is randomised in
# 1..254 to dodge the network and broadcast addresses.
_RFC5737_BLOCKS = (
    (192, 0, 2),
    (198, 51, 100),
    (203, 0, 113),
)

_RFC3849_PREFIX = "2001:db8"

_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_IPV6_RE = re.compile(r"^[0-9a-fA-F:]+$")
_URL_RE = re.compile(r"^(?:https?://|www\.)", re.IGNORECASE)


def _person(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    name = ctx.faker.name()
    return name.upper() if original.isupper() and " " in original else name


def _email(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    """PC-3: pin synthetic email to RFC 2606 reserved domains.

    The original's local-part and domain are both discarded — only the
    shape (``first.last@reserved``) is preserved. ``ctx.rng`` drives
    the domain pick so determinism stays intact even when ``ctx.faker``
    is freshly constructed without a seed (as in test fixtures).
    """
    domain = ctx.rng.choice(_RFC2606_DOMAINS)
    first = ctx.faker.first_name().lower()
    last = ctx.faker.last_name().lower()
    return f"{first}.{last}@{domain}"


def _phone(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    """Shape-preserving phone synthesis pinned to ACMA-reserved or
    widely-recognised dummy ranges so the twin cannot ring a real
    person.

    * Mobile (``04xx...`` or ``+61 4xx...``) → ``0491 570 DDD`` drama
      range, with ``DDD`` drawn from ``ctx.rng`` for per-seed variance.
      Prefix matches the original (``+61 491 570 DDD`` vs
      ``0491 570 DDD``) so E.164 stays E.164.
    * AU landline (``02/03/07/08 xxxx xxxx``) → same area-code digit
      + ``5550 DDDD`` (555 convention, extended to 5550 to push any
      chance of collision with the real 55xx-band to zero).
    * Anything else → 0491 570 drama fallback.
    """
    stripped = original.strip()
    rng = ctx.rng
    suffix3 = f"{rng.randint(0, 999):03d}"
    if stripped.startswith("+61"):
        return f"+61 491 570 {suffix3}"
    if stripped.startswith("04"):
        return f"0491 570 {suffix3}"
    if len(stripped) >= 2 and stripped[0] == "0" and stripped[1] in "2378":
        return f"0{stripped[1]} 5550 {rng.randint(0, 9999):04d}"
    return f"0491 570 {suffix3}"


def _address(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    return ctx.faker.address().replace("\n", ", ")


def _account(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    digits = re.sub(r"\D", "", original)
    if len(digits) == 16:
        return ctx.faker.numerify("#### #### #### ####").replace(" ", "-")
    if len(digits) >= 8:
        return ctx.faker.numerify("#" * len(digits))
    return ctx.faker.numerify("############")


def _ssn(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    return ctx.faker.numerify("###-##-####")


def _organization(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    return ctx.faker.company()


def _tax_id(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    groups = [len(g) for g in re.findall(r"\d+", original)]
    if groups and all(g == 3 for g in groups[:3]):
        return ctx.faker.numerify("### ### ###")
    if len(re.sub(r"\D", "", original)) == 9:
        return ctx.faker.numerify("#########")
    return ctx.faker.numerify(
        "#" * max(9, len(re.sub(r"\D", "", original) or "9" * 9))
    )


def _business_id(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    digits = re.sub(r"\D", "", original)
    if len(digits) == 11:
        return ctx.faker.numerify("## ### ### ###")
    if len(digits) == 9:
        return ctx.faker.numerify("#########")
    return ctx.faker.numerify("#" * max(8, len(digits)))


def _health_id(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    digits = re.sub(r"\D", "", original)
    if len(digits) == 10:
        return ctx.faker.numerify("### ### ####")
    return ctx.faker.numerify("#" * max(8, len(digits)))


def _synth_ipv4(ctx: GeneratorContext) -> str:
    net = ctx.rng.choice(_RFC5737_BLOCKS)
    last = ctx.rng.randint(1, 254)
    return f"{net[0]}.{net[1]}.{net[2]}.{last}"


def _synth_ipv6(ctx: GeneratorContext) -> str:
    groups = [f"{ctx.rng.randint(0, 0xffff):x}" for _ in range(6)]
    return f"{_RFC3849_PREFIX}:" + ":".join(groups)


def _synth_url(original: str, ctx: GeneratorContext) -> str:
    """Preserve scheme + trailing path, pin host to RFC 2606 reserved."""
    host_domain = ctx.rng.choice(_RFC2606_DOMAINS)
    stripped = original.strip()
    lower = stripped.lower()
    scheme = ""
    rest = stripped
    if lower.startswith("https://"):
        scheme, rest = "https://", stripped[len("https://"):]
    elif lower.startswith("http://"):
        scheme, rest = "http://", stripped[len("http://"):]
    elif lower.startswith("www."):
        rest = stripped[len("www."):]
    _, slash, path = rest.partition("/")
    tail = f"/{path}" if slash else ""
    return f"{scheme}{host_domain}{tail}"


def _identifier(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    """Generic identifier surrogate.

    PC-3: when the original looks like a URL / IPv4 / IPv6, route to a
    reserved-namespace generator so the synthetic cannot collide with a
    routable host. Otherwise fall back to the original shape-preserving
    character swap.
    """
    stripped = original.strip()
    if _IPV4_RE.match(stripped):
        return _synth_ipv4(ctx)
    if ":" in stripped and _IPV6_RE.match(stripped):
        return _synth_ipv6(ctx)
    if _URL_RE.match(stripped):
        return _synth_url(stripped, ctx)

    fake = ctx.faker

    def repl(ch: str) -> str:
        if ch.isdigit():
            return fake.numerify("#")
        if ch.isalpha():
            return (
                fake.bothify("?").upper() if ch.isupper()
                else fake.bothify("?").lower()
            )
        return ch

    return "".join(repl(c) for c in original)


def _date(entity_type: str, original: str, ctx: GeneratorContext) -> str:
    return ctx.faker.date()


_BY_TYPE: dict[str, Generator] = {
    "person": _person,
    "email": _email,
    "phone": _phone,
    "address": _address,
    "account": _account,
    "ssn": _ssn,
    "organization": _organization,
    "tax_id": _tax_id,
    "business_id": _business_id,
    "health_id": _health_id,
    "identifier": _identifier,
    "date": _date,
}


def for_type(entity_type: str) -> Generator:
    """Return a legacy generator for ``entity_type`` (identifier fallback)."""
    return _BY_TYPE.get(entity_type, _identifier)
