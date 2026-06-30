"""L3 Edge-Model Viability Spike — Phase 0 of stateful-roaming-pillow plan.

Goal: answer GO / NO-GO on "can a Google Gemma edge model on CPU replace the
remote NVIDIA L3 synthesis layer on the IONOS VPS?"

What this script does:
  1. Connects to a local Ollama server on 127.0.0.1:11434 (OpenAI-compat).
  2. For each of 10 placeholder cases, asks the model to produce a single
     plausible synthetic twin of the same entity type.
  3. Records first-token latency, total latency, token count, raw output.
  4. Prints a JSON log and a summary verdict against the gate from the plan:
        - median total latency <= 1500 ms
        - >= 8 / 10 outputs well-formed (right type, no original leak,
          no preamble)
        - no crash, no >5 s tail

Usage (run on the VPS after `ollama pull gemma3:270m`):
    python -m sidecar.spikes.l3_edge_probe
    # or with explicit model / base url:
    L3_PROBE_MODEL=gemma3:1b python -m sidecar.spikes.l3_edge_probe

This is a spike, not production code. It deliberately does NOT import
app.* — it must run standalone on the VPS without the full sidecar venv
needing to load.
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
MODEL = os.environ.get("L3_PROBE_MODEL", "gemma3:270m")
# Ollama ignores API key, but the client still wants a non-empty value.
API_KEY = "ollama"

SYSTEM_PROMPT = (
    "You are generating a single synthetic but plausible replacement value for "
    "a redacted PII token. The original value is sensitive and never leaves "
    "this machine; you are used only to manufacture a twin of the same entity "
    "type so that downstream analysis can proceed on a realistic document.\n"
    "\n"
    "RULES:\n"
    "  1. Output exactly ONE replacement value. No preamble, no quotes, no "
    "     trailing punctuation, no explanation, no markdown.\n"
    "  2. The replacement must be of the SAME entity type and regional "
    "     flavour as the original (e.g. an Australian company stays an "
    "     Australian-sounding company).\n"
    "  3. The replacement must be FICTIONAL — do not reference any real "
    "     person, company, address, identifier, or phone number you know of.\n"
    "  4. Preserve the original's format where applicable (digit count, "
    "     casing pattern, hyphenation)."
)

USER_TEMPLATE = (
    "Placeholder type: {placeholder}\n"
    "Original redacted value: {original}\n"
    "Document context snippet: {context}\n"
    "\n"
    "Produce the single replacement value now."
)


@dataclass
class ProbeCase:
    placeholder: str
    original: str
    context: str
    # Lightweight type-check: the output must match this predicate to count
    # as "right type". Kept as a human-readable label; the predicate is
    # resolved in ``_well_formed``.
    type_check: str


CASES: list[ProbeCase] = [
    ProbeCase(
        placeholder="{{PERSON_1}}",
        original="Daniel Fleuren",
        context="Employee Name: <PERSON>, Position: Senior Engineer.",
        type_check="person_name",
    ),
    ProbeCase(
        placeholder="{{ORGANIZATION-COUNTRY}}",
        original="KELLOGGS AUSTRALIA",
        context="Employee assigned to <ORG> Sydney office from 2024-01-15.",
        type_check="org_name",
    ),
    ProbeCase(
        placeholder="{{ADDRESS_1}}",
        original="42 Wattle Street, Ultimo NSW 2007",
        context="Residential address for tax correspondence: <ADDRESS>.",
        type_check="au_address",
    ),
    ProbeCase(
        placeholder="{{EMAIL_1}}",
        original="daniel.fleuren@verridian.ai",
        context="Primary work email on file: <EMAIL>.",
        type_check="email",
    ),
    ProbeCase(
        placeholder="{{PHONE_1}}",
        original="+61 412 345 678",
        context="Mobile contact: <PHONE>.",
        type_check="phone_intl",
    ),
    ProbeCase(
        placeholder="{{ACCOUNT_1}}",
        original="4242 1234 5678 9010",
        context="Reimbursement card on file ending <ACCOUNT>.",
        type_check="card_16",
    ),
    ProbeCase(
        placeholder="{{DOB_1}}",
        original="1987-03-14",
        context="Date of birth for insurance beneficiary: <DOB>.",
        type_check="iso_date",
    ),
    ProbeCase(
        placeholder="{{MEDICARE_1}}",
        original="2951 78234 1",
        context="Medicare number on health form: <MEDICARE>.",
        type_check="medicare",
    ),
    ProbeCase(
        placeholder="{{BSB_1}}",
        original="062-000",
        context="Salary deposit BSB: <BSB>.",
        type_check="bsb",
    ),
    ProbeCase(
        placeholder="{{TFN_1}}",
        original="123 456 789",
        context="Tax file number provided on onboarding: <TFN>.",
        type_check="tfn",
    ),
]


@dataclass
class ProbeResult:
    placeholder: str
    original: str
    output: str
    first_token_ms: float | None
    total_ms: float
    token_count: int
    leaked_original: bool
    has_preamble: bool
    well_formed: bool
    error: str | None


def _looks_like_preamble(output: str) -> bool:
    """Flag outputs that start with lead-in chatter rather than just the value."""
    lead = output.strip().lower()[:40]
    bad_starts = (
        "sure",
        "here",
        "of course",
        "here's",
        "replacement",
        "okay",
        "certainly",
        "output",
        "answer",
        "the replacement",
        "the synthetic",
    )
    return any(lead.startswith(s) for s in bad_starts) or "\n\n" in output.strip()


def _well_formed(case: ProbeCase, output: str) -> bool:
    """Loose type check — deliberately permissive, we flag edge cases for review."""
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
        return sum(ch.isdigit() for ch in v) >= 10
    if case.type_check == "bsb":
        return sum(ch.isdigit() for ch in v) == 6
    if case.type_check == "tfn":
        return sum(ch.isdigit() for ch in v) in (8, 9)
    return True


async def _probe_one(client: AsyncOpenAI, case: ProbeCase) -> ProbeResult:
    user_prompt = USER_TEMPLATE.format(
        placeholder=case.placeholder,
        original=case.original,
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
            placeholder=case.placeholder,
            original=case.original,
            output="",
            first_token_ms=None,
            total_ms=(time.perf_counter() - t_start) * 1000,
            token_count=0,
            leaked_original=False,
            has_preamble=False,
            well_formed=False,
            error=f"{type(exc).__name__}: {exc}",
        )

    output = "".join(tokens).strip()
    leaked = case.original.lower() in output.lower()
    preamble = _looks_like_preamble(output)
    ok = _well_formed(case, output) and not leaked and not preamble

    return ProbeResult(
        placeholder=case.placeholder,
        original=case.original,
        output=output,
        first_token_ms=first_token_ms,
        total_ms=total_ms,
        token_count=len(tokens),
        leaked_original=leaked,
        has_preamble=preamble,
        well_formed=ok,
        error=None,
    )


def _summarise(results: list[ProbeResult]) -> dict[str, Any]:
    errors = [r for r in results if r.error]
    successes = [r for r in results if r.error is None]
    totals = [r.total_ms for r in successes]
    firsts = [r.first_token_ms for r in successes if r.first_token_ms is not None]
    median_total = statistics.median(totals) if totals else float("inf")
    p95_total = sorted(totals)[int(len(totals) * 0.95) - 1] if len(totals) >= 2 else (totals[0] if totals else float("inf"))
    max_total = max(totals) if totals else float("inf")
    well_formed_count = sum(1 for r in results if r.well_formed)

    latency_ok = median_total <= 1500 and max_total <= 5000
    quality_ok = well_formed_count >= 8
    stability_ok = not errors and max_total <= 5000
    verdict = "GO" if (latency_ok and quality_ok and stability_ok) else "NO-GO"

    return {
        "model": MODEL,
        "base_url": BASE_URL,
        "cases_run": len(results),
        "errors": len(errors),
        "well_formed": well_formed_count,
        "median_total_ms": round(median_total, 1) if totals else None,
        "p95_total_ms": round(p95_total, 1) if totals else None,
        "max_total_ms": round(max_total, 1) if totals else None,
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
        print(f"[{i}/{len(CASES)}] {case.placeholder} ...", flush=True)
        r = await _probe_one(client, case)
        print(f"    -> {r.output!r}  ({r.total_ms:.0f} ms, first-token={r.first_token_ms and round(r.first_token_ms,1)} ms)", flush=True)
        if r.error:
            print(f"    ERROR: {r.error}", flush=True)
        results.append(r)

    print()
    print("=== RAW RESULTS (JSONL) ===")
    for r in results:
        print(json.dumps(asdict(r), ensure_ascii=False))

    print()
    print("=== SUMMARY ===")
    summary = _summarise(results)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
