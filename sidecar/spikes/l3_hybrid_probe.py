"""L3 Hybrid-Realistic Probe — free-form types only, multi-sample.

The v2 probe tested 10 PII types with one sample each. Under the hybrid
design the edge LLM only handles free-form types (person, org, address,
email); structured numeric types (phone, card, DOB, medicare, BSB, TFN,
etc.) go through regex generators. This probe mirrors that split: only
the four free-form types are sent to the LLM, and each type is sampled
5 times so we get variance / consistency signal rather than a single
lucky-or-unlucky draw.

Same env overrides as v2: ``L3_PROBE_MODEL``, ``L3_PROBE_BASE_URL``.
Default model is ``nemotron-mini:latest`` (4.2B Q4_K_M) — the hybrid
speed pick that needs confirmation on this box.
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
MODEL = os.environ.get("L3_PROBE_MODEL", "nemotron-mini:latest")
SAMPLES_PER_TYPE = int(os.environ.get("L3_PROBE_SAMPLES", "5"))
API_KEY = "ollama"

SYSTEM_PROMPT = (
    "You are a synthetic-data generator. You will be given the ENTITY TYPE of "
    "a redacted value (never the original). Produce one realistic but entirely "
    "FICTIONAL value of that type and regional flavour.\n"
    "\n"
    "RULES:\n"
    "  1. Output exactly ONE value. No preamble, no quotes, no punctuation, "
    "     no explanation.\n"
    "  2. Match the requested format.\n"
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
    label: str
    type_hint: str
    regional: str
    format_hint: str
    context: str
    type_check: str


CASES: list[ProbeCase] = [
    ProbeCase("person",
        type_hint="person full name",
        regional="Australian",
        format_hint="First Last (ASCII)",
        context="Employee Name: <PERSON>, Position: Senior Engineer.",
        type_check="person_name"),
    ProbeCase("organization",
        type_hint="large FMCG company with country suffix",
        regional="Australian",
        format_hint="NAME COUNTRY (uppercase)",
        context="Employee assigned to <ORG> Sydney office from 2024-01-15.",
        type_check="org_name"),
    ProbeCase("address",
        type_hint="residential street address",
        regional="Australian (Sydney metro)",
        format_hint="<num> <street>, <suburb> NSW <4-digit postcode>",
        context="Residential address for tax correspondence: <ADDRESS>.",
        type_check="au_address"),
    ProbeCase("email",
        type_hint="work email address",
        regional="generic",
        format_hint="first.last@domain.tld",
        context="Primary work email on file: <EMAIL>.",
        type_check="email"),
]


@dataclass
class ProbeResult:
    label: str
    sample_idx: int
    output: str
    first_token_ms: float | None
    total_ms: float
    has_placeholder_echo: bool
    has_preamble: bool
    well_formed: bool
    error: str | None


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
    return True


async def _probe_one(client: AsyncOpenAI, case: ProbeCase, idx: int) -> ProbeResult:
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
            case.label, idx, "", None,
            (time.perf_counter() - t_start) * 1000,
            False, False, False, f"{type(exc).__name__}: {exc}",
        )

    output = "".join(tokens).strip()
    echo = "{{" in output or ("<" in output and ">" in output)
    preamble = _looks_like_preamble(output)
    ok = _well_formed(case, output) and not echo and not preamble

    return ProbeResult(
        case.label, idx, output, first_token_ms, total_ms,
        echo, preamble, ok, None,
    )


def _summarise(results: list[ProbeResult]) -> dict[str, Any]:
    errors = [r for r in results if r.error]
    successes = [r for r in results if r.error is None]
    totals = [r.total_ms for r in successes]
    well_formed_count = sum(1 for r in results if r.well_formed)

    # Per-type breakdown.
    per_type: dict[str, dict[str, Any]] = {}
    by_label: dict[str, list[ProbeResult]] = {}
    for r in results:
        by_label.setdefault(r.label, []).append(r)
    for label, rs in by_label.items():
        per_type[label] = {
            "samples": len(rs),
            "well_formed": sum(1 for r in rs if r.well_formed),
            "median_ms": round(statistics.median(r.total_ms for r in rs), 1),
            "outputs": [r.output for r in rs],
        }

    # Exclude cold-start from warm-max.
    warm_totals = sorted(totals)[:-1] if len(totals) >= 2 else totals
    median_total = statistics.median(totals) if totals else float("inf")
    warm_max = max(warm_totals) if warm_totals else float("inf")

    # Gate: ≥90% well-formed across all samples, median ≤1500 ms, warm max ≤3000 ms.
    quality_rate = well_formed_count / len(results) if results else 0.0
    latency_ok = median_total <= 1500 and warm_max <= 3000
    quality_ok = quality_rate >= 0.9
    stability_ok = not errors
    verdict = "GO" if (latency_ok and quality_ok and stability_ok) else "NO-GO"

    return {
        "model": MODEL,
        "samples_per_type": SAMPLES_PER_TYPE,
        "total_calls": len(results),
        "errors": len(errors),
        "well_formed_total": well_formed_count,
        "well_formed_rate": round(quality_rate, 3),
        "median_total_ms": round(median_total, 1) if totals else None,
        "warm_max_total_ms": round(warm_max, 1) if warm_totals else None,
        "per_type": per_type,
        "gate_latency": latency_ok,
        "gate_quality": quality_ok,
        "gate_stability": stability_ok,
        "verdict": verdict,
    }


async def main() -> None:
    client = AsyncOpenAI(api_key=API_KEY, base_url=BASE_URL)
    results: list[ProbeResult] = []
    for case in CASES:
        for i in range(1, SAMPLES_PER_TYPE + 1):
            print(f"[{case.label} {i}/{SAMPLES_PER_TYPE}] ...", flush=True, end=" ")
            r = await _probe_one(client, case, i)
            ok = "OK  " if r.well_formed else "FAIL"
            print(f"{ok} {r.output!r} ({r.total_ms:.0f} ms)", flush=True)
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
