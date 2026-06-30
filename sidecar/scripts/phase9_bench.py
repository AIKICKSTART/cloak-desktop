"""Phase 9 benchmarks — ABR register + deterministic entity engine.

Runs in-process (no sidecar needed):

    SIDECAR=sidecar
    cd "$SIDECAR"
    ABR_INDEX_PATH=data/abr_index.sqlite \\
    GNAF_INDEX_PATH=data/gnaf_index.sqlite \\
    ASGS_INDEX_PATH=data/asgs_index.sqlite \\
      .venv/Scripts/python.exe scripts/phase9_bench.py

Measures:
  1. Cold-start: import, ``refresh_registry()``, lazy-index load.
  2. ABR probe: cold + warm + 10k query p50 / p95 / p99.
  3. Generator throughput: ABN/ACN with-and-without register, addresses,
     orgs, persons, phone, account — ops/sec.
  4. End-to-end: ``phi_mapper.generate_synthetic`` per entity type.
  5. Memory: peak RSS after full registry load (psutil if available).
  6. Zero-leak regression: DLP sample PII absent from synthesised text.

Prints a structured report to stdout. No external services touched.
"""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))


# Shared entity-type workload for end-to-end and session-turnover benches.
_ENTITY_MIX: list[tuple[str, str]] = [
    ("business_id", "12345678901"),
    ("acn", "123456782"),
    ("address", "10 George Street, Sydney NSW 2000"),
    ("organization", "Commonwealth Bank Pty Ltd"),
    ("person", "Jane Smith"),
    ("account", "062-001 12345678"),
    ("phone", "0412 345 678"),
    ("email", "jane@example.com"),
    ("tax_id", "123 456 782"),
    ("health_id", "2428 77813 2"),
]


def _now_us() -> float:
    return time.perf_counter() * 1e6


def _fmt(us: float) -> str:
    if us >= 1000:
        return f"{us / 1000:7.2f} ms"
    return f"{us:7.1f} us"


def _percentiles(samples: list[float]) -> tuple[float, float, float, float]:
    s = sorted(samples)
    n = len(s)
    p50 = s[n // 2]
    p95 = s[min(n - 1, int(n * 0.95))]
    p99 = s[min(n - 1, int(n * 0.99))]
    mean = statistics.fmean(s)
    return p50, p95, p99, mean


def _rss_mb() -> float | None:
    try:
        import psutil
        return psutil.Process().memory_info().rss / (1024 * 1024)
    except Exception:
        return None


def _section(title: str) -> None:
    print()
    print("=" * 72)
    print(f"  {title}")
    print("=" * 72)


def bench_cold_start() -> None:
    _section("1. Cold start")

    t0 = _now_us()
    from app.services.entity_generators import refresh_registry, registry
    t1 = _now_us()
    print(f"  import app.services.entity_generators: {_fmt(t1 - t0)}")

    t0 = _now_us()
    refresh_registry()
    t1 = _now_us()
    print(f"  refresh_registry():                    {_fmt(t1 - t0)}")

    print(f"  types wired:                           {sorted(registry)}")


def bench_abr_probe() -> None:
    _section("2. ABR register probe latency")

    from app.services.entity_generators.au_id import try_load
    gen = try_load()
    if gen._register is None:
        print("  ABR_INDEX_PATH not set or file missing — skipping.")
        return
    reg = gen._register

    t0 = _now_us()
    reg.contains_abn("11000000948")  # Qantas ABN, cold lookup opens connection
    t1 = _now_us()
    print(f"  cold probe (opens connection + SELECT): {_fmt(t1 - t0)}")

    t0 = _now_us()
    for _ in range(1000):
        reg.contains_abn("11000000948")
    t1 = _now_us()
    print(f"  1000 hit probes (avg):                  {_fmt((t1 - t0) / 1000)}")

    t0 = _now_us()
    for _ in range(1000):
        reg.contains_abn("99999999999")
    t1 = _now_us()
    print(f"  1000 miss probes (avg):                 {_fmt((t1 - t0) / 1000)}")

    rng = Random(12345)
    samples_hit: list[float] = []
    samples_miss: list[float] = []
    for _ in range(10_000):
        # Half queries target the known registered ABN, half fabricate a
        # likely-miss digit string. Measures distribution not just mean.
        if rng.random() < 0.5:
            t0 = _now_us()
            reg.contains_abn("11000000948")
            samples_hit.append(_now_us() - t0)
        else:
            probe = "".join(str(rng.randint(0, 9)) for _ in range(11))
            t0 = _now_us()
            reg.contains_abn(probe)
            samples_miss.append(_now_us() - t0)

    p50h, p95h, p99h, meanh = _percentiles(samples_hit)
    p50m, p95m, p99m, meanm = _percentiles(samples_miss)
    print(f"  ABN  hit  {len(samples_hit):>5}x : "
          f"p50 {_fmt(p50h)}  p95 {_fmt(p95h)}  p99 {_fmt(p99h)}  mean {_fmt(meanh)}")
    print(f"  ABN  miss {len(samples_miss):>5}x : "
          f"p50 {_fmt(p50m)}  p95 {_fmt(p95m)}  p99 {_fmt(p99m)}  mean {_fmt(meanm)}")

    # Random sampling to estimate what fraction of random 11-digit strings
    # happen to be checksum-valid AND in the ABR — this is the risk
    # Phase 9 closes. Expect ~0.2% (20M registered / 10^10 shape-valid).
    from app.services.checksum import generate_valid_abn
    bench_rng = Random(42)
    hits = 0
    trials = 5000
    t0 = _now_us()
    for _ in range(trials):
        candidate = generate_valid_abn(bench_rng)
        if reg.contains_abn(candidate):
            hits += 1
    t1 = _now_us()
    rate = hits / trials
    # Expected collision rate: 20.13M registered ABNs / (10^10 * 10/89)
    # ~ 2%. That's exactly why Phase 9 matters — without PC-2 cross-check,
    # ~1 in 50 checksum-valid synthetic ABNs collides with a real one.
    print(f"  checksum-valid ABN collision rate over {trials} trials: "
          f"{hits}/{trials} = {rate * 100:.3f}% "
          f"(expected ~2.0% given 20.13M registered)")
    print(f"  {trials} generate+probe cycles total:      {_fmt(t1 - t0)} "
          f"(avg {_fmt((t1 - t0) / trials)})")


def bench_generator_throughput() -> None:
    _section("3. Generator throughput (hot path — ctx hoisted)")

    from faker import Faker
    from app.services.entity_generators import GeneratorContext, resolve
    from app.services.entity_generators.au_id import AuIdentifierGenerator

    # Hoist the Faker instance — constructing en_AU is ~1ms and would
    # dominate the per-call timings if it ran inside the hot loop.
    # A single Faker is reused, matching how phi_mapper does it.
    shared_faker = Faker("en_AU")

    def _ctx(seed: int) -> GeneratorContext:
        return GeneratorContext(
            session_id="bench",
            faker=shared_faker,
            rng=Random(seed),
        )

    # Phase 8 baseline: no-register ABN generator.
    plain = AuIdentifierGenerator()
    t0 = _now_us()
    for s in range(10_000):
        plain("business_id", "", _ctx(s))
    t1 = _now_us()
    print(f"  ABN, no-register        10k: "
          f"{_fmt(t1 - t0)}  ({10_000 / ((t1 - t0) / 1e6):.0f}/s)")

    # Phase 9: register-attached ABN (production dispatch).
    gen_abn = resolve("business_id")
    t0 = _now_us()
    for s in range(10_000):
        gen_abn("business_id", "", _ctx(s))
    t1 = _now_us()
    print(f"  ABN, register-attached  10k: "
          f"{_fmt(t1 - t0)}  ({10_000 / ((t1 - t0) / 1e6):.0f}/s)")

    gen_acn = resolve("acn")
    t0 = _now_us()
    for s in range(10_000):
        gen_acn("acn", "", _ctx(s))
    t1 = _now_us()
    print(f"  ACN, register-attached  10k: "
          f"{_fmt(t1 - t0)}  ({10_000 / ((t1 - t0) / 1e6):.0f}/s)")

    # Non-AU-id generators for comparison.
    for entity_type, label, iters in (
        ("address", "address (G-NAF or ASGS)", 5_000),
        ("organization", "organization            ", 5_000),
        ("person", "person                  ", 5_000),
        ("account", "account                 ", 5_000),
    ):
        gen = resolve(entity_type)
        t0 = _now_us()
        for s in range(iters):
            gen(entity_type, "", _ctx(s))
        t1 = _now_us()
        print(f"  {label}  {iters:>5}: "
              f"{_fmt(t1 - t0)}  ({iters / ((t1 - t0) / 1e6):.0f}/s)")


def bench_phi_mapper_end_to_end() -> None:
    _section("4. phi_mapper.generate_synthetic (full pipeline)")

    os.environ.setdefault(
        "SECURITY_VAULT_MASTER_KEY",
        "bench-key-not-a-secret",
    )
    from app.services.phi_mapper import generate_synthetic

    for entity_type, original in _ENTITY_MIX:
        iters = 500
        t0 = _now_us()
        for i in range(iters):
            # Vary the session so the lru_cache in phi_mapper._faker stays
            # warm but the HMAC seed still flows end-to-end.
            generate_synthetic(
                entity_type, original, session_id=f"bench-{i}"
            )
        t1 = _now_us()
        avg = (t1 - t0) / iters
        print(f"  {entity_type:<13}  {iters:>5}x: "
              f"{_fmt(t1 - t0)}  avg {_fmt(avg)}  "
              f"({iters / ((t1 - t0) / 1e6):.0f}/s)")


def bench_session_turnover() -> None:
    _section("5. Whole-document synth turnover (phi_map_session)")

    from app.session import Replacement, Session
    from app.services.phi_mapper import phi_map_session

    for n_entities in (20, 100, 500):
        replacements = [
            Replacement(
                placeholder=f"{{{{ENT_{i}}}}}",
                original=orig,
                entity_type=et,
                confidence=0.95,
                source="rule",
            )
            for i, (et, orig) in enumerate(
                _ENTITY_MIX * (n_entities // len(_ENTITY_MIX) + 1)
            )
        ][:n_entities]
        session = Session(
            document_id=f"bench-{n_entities}",
            filename="bench.pdf",
            pdf_bytes=b"",
            transformed_text=" ".join(r.placeholder for r in replacements),
            replacements=replacements,
        )
        t0 = _now_us()
        phi_map_session(session)
        t1 = _now_us()
        per = (t1 - t0) / n_entities
        print(f"  {n_entities:>4} entities -> "
              f"{_fmt(t1 - t0)} total  ({_fmt(per)}/entity)")


def bench_memory() -> None:
    _section("6. Memory footprint")

    rss = _rss_mb()
    if rss is None:
        print("  psutil not installed — run `pip install psutil` to enable.")
        return
    print(f"  current process RSS: {rss:.1f} MB")
    print("  (compare to 8 GB VPS budget; ABR + G-NAF + ASGS indexes "
          "are read on demand, not held resident)")


def zero_leak_regression() -> None:
    _section("7. Zero-leak sanity (synthetic ABN generator never emits a real one)")

    from faker import Faker
    from app.services.entity_generators import GeneratorContext, resolve
    from app.services.entity_generators.au_id import try_load

    gen = resolve("business_id")
    probe = try_load()._register
    if probe is None:
        print("  ABR_INDEX_PATH not set — skipping.")
        return

    trials = 5000
    hits = 0
    for s in range(trials):
        ctx = GeneratorContext(
            session_id="leak-test",
            faker=Faker("en_AU"),
            rng=Random(s),
        )
        out = gen("business_id", "", ctx)
        if probe.contains_abn(out):
            hits += 1
    verdict = "PASS" if hits == 0 else f"FAIL ({hits}/{trials} emitted ABNs exist in ABR)"
    print(f"  {trials} generator calls vs real ABR: {verdict}")


def main() -> int:
    print(f"Phase 9 benchmarks — python {sys.version.split()[0]}")
    print(f"ABR_INDEX_PATH  = {os.getenv('ABR_INDEX_PATH') or '(unset)'}")
    print(f"GNAF_INDEX_PATH = {os.getenv('GNAF_INDEX_PATH') or '(unset)'}")
    print(f"ASGS_INDEX_PATH = {os.getenv('ASGS_INDEX_PATH') or '(unset)'}")

    bench_cold_start()
    bench_abr_probe()
    bench_generator_throughput()
    bench_phi_mapper_end_to_end()
    bench_session_turnover()
    bench_memory()
    zero_leak_regression()

    print()
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
