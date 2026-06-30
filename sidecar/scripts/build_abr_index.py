"""Build the compiled ABR membership SQLite from ABR Bulk Extract ZIPs.

Input:  one or more ``public_split_*.zip`` files as published by the
        Australian Business Register (ATO) on data.gov.au under
        CC BY 3.0 AU.

Output: a SQLite file with two membership-only tables consumed by
        the Phase 9 ABN/ACN not-in-register cross-check
        (``sidecar/app/services/entity_generators/au_id.py``)::

            CREATE TABLE registered_abns (
                abn TEXT PRIMARY KEY            -- 11-digit ABN as string
            );
            CREATE TABLE registered_acns (
                acn TEXT PRIMARY KEY            -- 9-digit ACN as string
            );

Policy rationale — **only the identifier columns are retained**.
The Bulk Extract also carries entity names, trading names, addresses,
GST status, and ASIC company type. None of that is needed for the
PC-2 rejection test; retaining it would make the compiled index
itself PII-bearing. The stripped-down index answers exactly one
question per identifier: *has this ABN/ACN ever been issued?*

Run from the repo root — pass every split ZIP::

    python sidecar/scripts/build_abr_index.py \\
        --input  sidecar/data/raw/abr/public_split_1_10.zip \\
        --input  sidecar/data/raw/abr/public_split_11_20.zip \\
        --output sidecar/data/abr_index.sqlite
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from typing import Iterator


# Streamed insert batch size — trades peak memory for executemany throughput.
_BATCH = 20_000


def _iter_abr_records(stream) -> Iterator[tuple[str, str | None]]:
    """Yield (abn, acn_or_None) from an ABR Bulk Extract XML stream.

    Uses iterparse + element clearing so peak memory stays bounded
    regardless of the 600+ MB per-file size.
    """
    abn_val: str | None = None
    acn_val: str | None = None
    for event, elem in ET.iterparse(stream, events=("end",)):
        tag = elem.tag
        if tag == "ABN":
            abn_val = (elem.text or "").strip()
        elif tag == "ASICNumber":
            acn_val = (elem.text or "").strip() or None
        elif tag == "ABR":
            if abn_val and len(abn_val) == 11 and abn_val.isdigit():
                yield abn_val, (acn_val if acn_val and acn_val.isdigit() else None)
            abn_val = None
            acn_val = None
            elem.clear()


def _open_writers(conn: sqlite3.Connection) -> None:
    # journal/synchronous off = one-shot ingest throughput tuning. The output
    # is deleted-and-rebuilt on any failure (see main()), so the crash-safety
    # we're sacrificing would only protect a partial index we wouldn't keep.
    # Flip these back if a future resume-from-partial path is added.
    conn.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous  = OFF;
        PRAGMA temp_store   = MEMORY;
        CREATE TABLE IF NOT EXISTS registered_abns (abn TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS registered_acns (acn TEXT PRIMARY KEY);
        """
    )


def _flush(
    conn: sqlite3.Connection,
    abn_batch: list[tuple[str]],
    acn_batch: list[tuple[str]],
) -> None:
    if abn_batch:
        conn.executemany(
            "INSERT OR IGNORE INTO registered_abns (abn) VALUES (?)", abn_batch
        )
    if acn_batch:
        conn.executemany(
            "INSERT OR IGNORE INTO registered_acns (acn) VALUES (?)", acn_batch
        )


def _process_zip(
    zip_path: Path, conn: sqlite3.Connection
) -> tuple[int, int]:
    """Stream every *.xml inside ``zip_path`` into the two tables."""
    total_abn = 0
    total_acn = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        xml_members = sorted(n for n in zf.namelist() if n.lower().endswith(".xml"))
        for member in xml_members:
            print(f"  {zip_path.name} :: {member}")
            abn_batch: list[tuple[str]] = []
            acn_batch: list[tuple[str]] = []
            per_file_abn = 0
            per_file_acn = 0
            with zf.open(member, "r") as stream:
                for abn, acn in _iter_abr_records(stream):
                    abn_batch.append((abn,))
                    per_file_abn += 1
                    if acn is not None:
                        acn_batch.append((acn,))
                        per_file_acn += 1
                    if len(abn_batch) >= _BATCH:
                        _flush(conn, abn_batch, acn_batch)
                        abn_batch.clear()
                        acn_batch.clear()
            _flush(conn, abn_batch, acn_batch)
            conn.commit()
            total_abn += per_file_abn
            total_acn += per_file_acn
            print(
                f"    +{per_file_abn:,} ABN rows "
                f"(+{per_file_acn:,} ACN rows)"
            )
    return total_abn, total_acn


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        action="append",
        help="ABR Bulk Extract split ZIP (pass once per split)",
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="SQLite path"
    )
    args = parser.parse_args(argv)

    for zp in args.input:
        if not zp.is_file():
            print(f"error: input not found: {zp}", file=sys.stderr)
            return 2

    if args.output.exists():
        args.output.unlink()
    args.output.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(args.output) as conn:
        _open_writers(conn)
        grand_abn = 0
        grand_acn = 0
        for zp in args.input:
            print(f"Opening {zp} …")
            ab, ac = _process_zip(zp, conn)
            grand_abn += ab
            grand_acn += ac

        unique_abn = conn.execute(
            "SELECT COUNT(*) FROM registered_abns"
        ).fetchone()[0]
        unique_acn = conn.execute(
            "SELECT COUNT(*) FROM registered_acns"
        ).fetchone()[0]

    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(
        f"Wrote {args.output} — "
        f"{unique_abn:,} unique ABNs "
        f"({grand_abn:,} rows scanned), "
        f"{unique_acn:,} unique ACNs "
        f"({grand_acn:,} rows scanned), "
        f"{size_mb:.1f} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
