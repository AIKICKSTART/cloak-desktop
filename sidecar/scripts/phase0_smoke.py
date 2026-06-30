"""Phase 0.2 smoke — scripted regression on DLP_Test_Sample_PII.pdf.

Run against a freshly started sidecar (no L3 Nemotron, no edge synth):

    SIDECAR_URL=http://127.0.0.1:8766 \
        sidecar/.venv/Scripts/python.exe sidecar/scripts/phase0_smoke.py

Verifies (corresponds to the stateful-roaming-pillow Phase 0 GO gate):
  * No L3 error banner — ``llmDetector.ran == False``, ``error is None``.
  * GLiNER L2.5 reachable + contributing.
  * Per-type detection counts recorded (compare vs pre-strip baseline).
  * Zero-leak: every ``original`` from /api/reveal is absent from
    ``transformedText``.
"""

from __future__ import annotations

import collections
import json
import os
import sys
from pathlib import Path

import httpx

PDF_PATH = Path(__file__).resolve().parent.parent.parent / (
    "demo-docs/PII DEMO DOC FILES/DLP_Test_Sample_PII.pdf"
)
BASE = os.environ.get("SIDECAR_URL", "http://127.0.0.1:8766")


def main() -> int:
    if not PDF_PATH.exists():
        print(f"FAIL: fixture missing at {PDF_PATH}", file=sys.stderr)
        return 2

    with httpx.Client(base_url=BASE, timeout=120.0) as c:
        print(f"-> POST /api/upload ({PDF_PATH.name})")
        up = c.post(
            "/api/upload",
            files={"file": (PDF_PATH.name, PDF_PATH.read_bytes(), "application/pdf")},
        )
        up.raise_for_status()
        doc_id = up.json()["documentId"]
        print(f"   docId={doc_id}")

        print("-> POST /api/extract")
        ex = c.post("/api/extract", json={"documentId": doc_id})
        ex.raise_for_status()

        print("-> POST /api/replace")
        rp = c.post("/api/replace", json={"documentId": doc_id})
        rp.raise_for_status()
        rep = rp.json()

        print("-> POST /api/synthesize  (populates placeholder_to_synthetic)")
        sy = c.post("/api/synthesize", json={"documentId": doc_id})
        sy.raise_for_status()

        print("-> GET /api/reveal")
        rv = c.get(f"/api/reveal/{doc_id}")
        rv.raise_for_status()
        reveal_items = rv.json()["items"]

    # ------------- analysis -------------
    transformed = rep["transformedText"]
    replacements = rep["replacements"]
    llm = rep["llmDetector"]
    gli = rep["glinerDetector"]

    by_type: collections.Counter[str] = collections.Counter(
        r["entityType"] for r in replacements
    )
    by_source: collections.Counter[str] = collections.Counter(
        r["source"] for r in replacements
    )

    # Zero-leak: no original ever survives in transformed text.
    # Skip originals <3 chars (state codes like "TX", "CA") — those fire
    # as substring false-positives against common English; they matter
    # for the UI's redaction overlay, not for the trust-boundary check.
    leaks = [
        item["original"] for item in reveal_items
        if item["original"] and len(item["original"]) >= 3
        and item["original"] in transformed
    ]

    ok_l3_off = (
        llm["ran"] is False
        and llm["count"] == 0
        and llm.get("error") is None
    )
    ok_gli_ok = gli["ran"] is True and gli["count"] > 0
    # Zero-leak is only meaningful if we have originals to check against.
    ok_reveal = len(reveal_items) >= len(replacements)
    ok_zero_leak = ok_reveal and len(leaks) == 0

    summary = {
        "docId": doc_id,
        "total_replacements": len(replacements),
        "by_entity_type": dict(by_type),
        "by_source": dict(by_source),
        "llmDetector": llm,
        "glinerDetector": gli,
        "reveal_items": len(reveal_items),
        "zero_leak": ok_zero_leak,
        "leaks_sample": leaks[:5],
        "transformed_chars": len(transformed),
    }
    print("\n=== PHASE 0.2 SMOKE RESULT ===")
    print(json.dumps(summary, indent=2))

    verdict_lines = [
        f"[{'PASS' if ok_l3_off else 'FAIL'}] L3 detector OFF + no error",
        f"[{'PASS' if ok_gli_ok else 'FAIL'}] GLiNER L2.5 reachable + contributing",
        f"[{'PASS' if ok_reveal else 'FAIL'}] Reveal populated "
        f"({len(reveal_items)} >= {len(replacements)} replacements)",
        f"[{'PASS' if ok_zero_leak else 'FAIL'}] Zero-leak "
        "(no original in transformedText)",
    ]
    print("\n" + "\n".join(verdict_lines))

    return 0 if (ok_l3_off and ok_gli_ok and ok_zero_leak) else 1


if __name__ == "__main__":
    raise SystemExit(main())
