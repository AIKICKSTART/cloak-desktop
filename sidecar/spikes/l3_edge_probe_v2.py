"""L3 Edge-Model Probe v2 — type-only prompt (original value withheld).

v1 (`l3_edge_probe.py`) fed the model the original PII value to mimic. Small
models cargo-culted it back verbatim. v2 drops the original from the prompt
entirely and gives only the placeholder + a type hint + a doc-context snippet
with the value redacted as ``<TYPE>``. This matches how the current
``synthesizer.py`` already calls NVIDIA and preserves the trust boundary
fully (no real PII leaves the sidecar).

Same env overrides as v1: ``L3_PROBE_MODEL``, ``L3_PROBE_BASE_URL``.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import time
from dataclasses import asdict, dataclass
from typing import Any

from openai import AsyncOpenAI

BASE_URL = os.environ.get("L3_PROBE_BASE_URL", "http://127.0.0.1:11434/v1")
MODEL = os.environ.get("L3_PROBE_MODEL", "gemma3:1b")
API_KEY = "ollama"

SYSTEM_PROMPT = (
    "You are a synthetic-data generator. You will be given the ENTITY TYPE of "
    "a redacted value (never the original). Produce one realistic but entirely "
    "FICTIONAL value of that type and regional flavour.\n"
    "\n"
    "RULES:\n"
    "  1. Output exactly ONE value. No preamble, no quotes, no punctuation, "
    "     no explanation.\n"
    "  2. Match the requested format (digit count, hyphenation, country code).\n"
    "  3. Do not echo the placeholder, do not output `{{...}}` tokens, do not "
    "     output the word 'example' or 'placeholder'.\n"
    "  4. Never reference any real person, company, address, or identifier."
)

USER_TEMPLATE = (
    "Entity type: {type_hint}\n"
    "Regional flavour: {regional}\n"
    "Required format: {format_hint}\n"
    "Context the value appears in (value itself is hidden): {context}\n"
    "\n"
    "Produce the fictional value now."
)


@dataclass
class ProbeCase:
    placeholder: str
    original: str               # never sent to the model — kept for leak check only
    type_hint: str
    regional: str
    format_hint: str
    context: str
    type_check: str


CASES: list[ProbeCase] = [
    ProbeCase("{{PERSON_1}}", "Daniel Fleuren",
        type_hint="person full name",
        regional="Australian",
        format_hint="First Last (ASCII)",
        context="Employee Name: <PERSON>, Position: Senior Engineer.",
        type_check="person_name"),
    ProbeCase("{{ORGANIZATION-COUNTRY}}", "KELLOGGS AUSTRALIA",
        type_hint="large FMCG company with country suffix",
        regional="Australian",
        format_hint="NAME COUNTRY (uppercase)",
        context="Employee assigned to <ORG> Sydney office from 2024-01-15.",
        type_check="org_name"),
    ProbeCase("{{ADDRESS_1}}", "42 Wattle Street, Ultimo NSW 2007",
        type_hint="residential street address",
        regional="Australian (Sydney metro)",
        format_hint="<num> <street>, <suburb> NSW <4-digit postcode>",
        context="Residential address for tax correspondence: <ADDRESS>.",
        type_check="au_address"),
    ProbeCase("{{EMAIL_1}}", "daniel.fleuren@verridian.ai",
        type_hint="work email address",
        regional="generic",
        format_hint="first.last@domain.tld",
        context="Primary work email on file: <EMAIL>.",
        type_check="email"),
    ProbeCase("{{PHONE_1}}", "+61 412 345 678",
        type_hint="mobile phone number",
        regional="Australian",
        format_hint="+61 4XX XXX XXX (with spaces)",
        context="Mobile contact: <PHONE>.",
        type_check="phone_intl"),
    ProbeCase("{{ACCOUNT_1}}", "4242 1234 5678 9010",
        type_hint="credit card number",
        regional="generic",
        format_hint="16 digits grouped 4-4-4-4 with spaces",
        context="Reimbursement card on file ending <ACCOUNT>.",
        type_check="card_16"),
    ProbeCase("{{DOB_1}}", "1987-03-14",
        type_hint="date of birth",
        regional="ISO",
        format_hint="YYYY-MM-DD",
        context="Date of birth for insurance beneficiary: <DOB>.",
        type_check="iso_date"),
    ProbeCase("{{MEDICARE_1}}", "2951 78234 1",
        type_hint="Medicare card number",
        regional="Australian",
        format_hint="10 digits grouped 4-5-1 with spaces",
        context="Medicare number on health form: <MEDICARE>.",
        type_check="medicare"),
    ProbeCase("{{BSB_1}}", "062-000",
        type_hint="bank BSB code",
        regional="Australian",
        format_hint="XXX-XXX (6 digits with hyphen)",
        context="Salary deposit BSB: <BSB>.",
        type_check="bsb"),
    ProbeCase("{{TFN_1}}", "123 456 789",
        type_hint="Tax File Number",
        regional="Australian",
        format_hint="XXX XXX XXX (9 digits with spaces)",
        context="Tax file number provided on onboarding: <TFN>.",
        type_check="tfn"),
]


@dataclass
class ProbeResult:
    placeholder: str
    original: str
    output: str
    first_token_ms: float | None
    total_ms: float
    token_count: int
    leaked_original_digits: bool
    has_placeholder_echo: bool
    has_preamble: bool
    well_formed: bool
    error: str | None


def _digits(s: str) -> str:
    return "".join(ch for ch in s if ch.isdigit())


def _looks_like_preamble(output: str) -> bool:
    lead = output.strip().lower()[:40]
    bad = ("sure", "here", "of course", "here's", "replacement", "okay",
           "certainly", "output", "answer", "the replacement", "the synthetic",
           "example", "let me")
    return any(lead.startswith(s) for s in bad) or "\n\n" in output.strip()


def _well_formed(case: ProbeCase, output: str) -> bool:
    v = output.strip().strip('"').strip("'")
    if not v or len(v) > 200:
        return False
    if case.type_check == "person_name":
        return bool(v.replace(" ", "").replace("-", "").replace("'", "").isalpha()) and " " in v
    if case.type_check == "org_name":
        return 2 <= len(v.split()) <= 8
    if case.type_check == "au_address":
        return any(ch.isdigit() for ch in v) and len(v.split()) >= 3
    if case.type_check == "email":
        return "@" in v and "." in v.split("@", 1)[-1]
    if case.type_check == "phone_intl":
        return sum(ch.isdigit() for ch in v) >= 9
    if case.type_check == "card_16":
        return sum(ch.isdigit() for ch in v) == 16
    if case.type_check == "iso_date":
        return len(v) >= 8 and v.count("-") >= 2
    if case.type_check == "medicare":
        return sum(ch.isdigit() for ch in v) == 10
    if case.type_check == "bsb":
        return sum(ch.isdigit() for ch in v) == 6
    if case.type_check == "tfn":
        return sum(ch.isdigit() for ch in v) == 9
    return True


async def _probe_one(client: AsyncOpenAI, case: ProbeCase) -> ProbeResult:
    user_prompt = USER_TEMPLATE.format(
        type_hint=case.type_hint,
        regional=case.regional,
        format_hint=case.format_hint,
        context=case.context,
    )
    first_token_ms: float | None = None
    tokens: list[str] = []
    t_start = time.perf_counter()
    try:
        stream = await client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            stream=True,
            temperature=0.7,
            max_tokens=64,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            piece = getattr(delta, "content", None)
            if not piece:
                continue
            if first_token_ms is None:
                first_token_ms = (time.perf_counter() - t_start) * 1000
            tokens.append(piece)
        total_ms = (time.perf_counter() - t_start) * 1000
    except Exception as exc:
        return ProbeResult(
            case.placeholder, case.original, "", None,
            (time.perf_counter() - t_start) * 1000, 0, False, False, False, False,
            f"{type(exc).__name__}: {exc}",
        )

    output = "".join(tokens).strip()
    leaked_digits = (
        len(_digits(case.original)) >= 6
        and _digits(case.original) in _digits(output)
    )
    echo = "{{" in output or "<" in output and ">" in output
    preamble = _looks_like_preamble(output)
    ok = _well_formed(case, output) and not leaked_digits and not echo and not preamble

    return ProbeResult(
        case.placeholder, case.original, output, first_token_ms, total_ms,
        len(tokens), leaked_digits, echo, preamble, ok, None,
    )


def _summarise(results: list[ProbeResult]) -> dict[str, Any]:
    errors = [r for r in results if r.error]
    successes = [r for r in results if r.error is None]
    totals = [r.total_ms for r in successes]
    firsts = [r.first_token_ms for r in successes if r.first_token_ms is not None]
    median_total = statistics.median(totals) if totals else float("inf")
    p95_total = sorted(totals)[int(len(totals) * 0.95) - 1] if len(totals) >= 2 else (totals[0] if totals else float("inf"))
    max_total = max(totals) if totals else float("inf")
    # Exclude cold-start outlier from latency gate (first call loads weights).
    warm_totals = sorted(totals)[:-1] if len(totals) >= 2 else totals
    warm_max = max(warm_totals) if warm_totals else max_total
    well_formed_count = sum(1 for r in results if r.well_formed)
    latency_ok = median_total <= 1500 and warm_max <= 3000
    quality_ok = well_formed_count >= 8
    stability_ok = not errors
    verdict = "GO" if (latency_ok and quality_ok and stability_ok) else "NO-GO"
    return {
        "model": MODEL,
        "cases_run": len(results),
        "errors": len(errors),
        "well_formed": well_formed_count,
        "median_total_ms": round(median_total, 1) if totals else None,
        "p95_total_ms": round(p95_total, 1) if totals else None,
        "max_total_ms": round(max_total, 1) if totals else None,
        "warm_max_total_ms": round(warm_max, 1) if warm_totals else None,
        "median_first_token_ms": round(statistics.median(firsts), 1) if firsts else None,
        "gate_latency": latency_ok,
        "gate_quality": quality_ok,
        "gate_stability": stability_ok,
        "verdict": verdict,
    }


async def main() -> None:
    client = AsyncOpenAI(api_key=API_KEY, base_url=BASE_URL)
    results: list[ProbeResult] = []
    for i, case in enumerate(CASES, 1):
        print(f"[{i}/{len(CASES)}] {case.placeholder} ({case.type_hint}) ...", flush=True)
        r = await _probe_one(client, case)
        print(f"    -> {r.output!r}  ({r.total_ms:.0f} ms)  well_formed={r.well_formed}", flush=True)
        if r.error:
            print(f"    ERROR: {r.error}", flush=True)
        results.append(r)

    print()
    print("=== RAW RESULTS (JSONL) ===")
    for r in results:
        print(json.dumps(asdict(r), ensure_ascii=False))

    print()
    print("=== SUMMARY ===")
    print(json.dumps(_summarise(results), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
