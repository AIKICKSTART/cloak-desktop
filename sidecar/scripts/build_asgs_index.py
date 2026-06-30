"""Build the compiled ASGS fallback SQLite from an ABS correspondence ZIP.

Input:  ``asgs2021_correspondences.zip`` as published by the Australian
        Bureau of Statistics (CC BY 4.0). Specifically, we only read
        ``CG_SAL_2021_POA_2021.xlsx`` — the Suburb And Locality (SAL) ↔
        Postal Area (POA) correspondence grid.

Output: a SQLite file with the **same two-table shape** that
        ``sidecar/app/services/entity_generators/gnaf_address.py`` reads
        from ``GNAF_INDEX_PATH``, so the address generator can transparently
        consume ASGS as a fallback when G-NAF is unavailable::

            CREATE TABLE street_names (
                name         TEXT NOT NULL,
                street_types TEXT NOT NULL
            );                              -- empty: ASGS has no streets
            CREATE TABLE suburb_postcode (
                suburb   TEXT NOT NULL,     -- SAL name, uppercase
                state    TEXT NOT NULL,     -- 2-3 letter abbreviation
                postcode TEXT NOT NULL      -- 4-digit
            );

Why empty ``street_names`` — PC-1's rejection index is "real streets must
not be drawn from". G-NAF provides that set. ASGS does not know street
names. An empty rejection set degrades gracefully to "every curated
synthetic stem passes", which is the correct behaviour when we're
running without G-NAF: the generator still composes a synthetic stem +
real locality triple, and the locality is ASGS-authoritative.

State derivation — ASGS correspondence files do not carry state codes.
We apply two rules in order:
  1. If the SAL name ends with a state suffix in parentheses
     (e.g. "Abbotsford (NSW)"), use that suffix as authoritative.
  2. Otherwise, map the 4-digit postcode via the Australia Post allocation
     ranges (NSW/ACT/VIC/QLD/SA/WA/TAS/NT).

Run from the repo root::

    python sidecar/scripts/build_asgs_index.py \\
        --input  sidecar/data/raw/asgs/asgs2021_correspondences.zip \\
        --output sidecar/data/asgs_index.sqlite
"""

from __future__ import annotations

import argparse
import io
import re
import sqlite3
import sys
import zipfile
from pathlib import Path

from openpyxl import load_workbook


_CORRESPONDENCE_MEMBER = "CG_SAL_2021_POA_2021.xlsx"

# ``Abbotsford (NSW)`` → state "NSW". Suffix is authoritative when present.
_STATE_SUFFIX_RE = re.compile(r"\s*\((ACT|NSW|NT|QLD|SA|TAS|VIC|WA)\)\s*$")

# Australia Post postcode → state. Inclusive ranges; gaps are real
# unallocated bands, so we leave those unmapped and skip them.
_POSTCODE_RANGES: list[tuple[int, int, str]] = [
    # NT: 0800-0999
    (800, 999, "NT"),
    # ACT satellite band
    (200, 299, "ACT"),
    # NSW main + outer metro
    (1000, 2599, "NSW"),
    # ACT main
    (2600, 2618, "ACT"),
    # NSW remainder
    (2619, 2899, "NSW"),
    # ACT outer
    (2900, 2920, "ACT"),
    # NSW tail
    (2921, 2999, "NSW"),
    # VIC
    (3000, 3999, "VIC"),
    # QLD
    (4000, 4999, "QLD"),
    # SA
    (5000, 5999, "SA"),
    # WA
    (6000, 6999, "WA"),
    # TAS
    (7000, 7999, "TAS"),
    # VIC business
    (8000, 8999, "VIC"),
    # QLD business
    (9000, 9999, "QLD"),
]


def _state_from_postcode(postcode: str) -> str | None:
    if not postcode.isdigit() or len(postcode) != 4:
        return None
    n = int(postcode)
    for lo, hi, state in _POSTCODE_RANGES:
        if lo <= n <= hi:
            return state
    return None


def _strip_state_suffix(name: str) -> tuple[str, str | None]:
    m = _STATE_SUFFIX_RE.search(name)
    if not m:
        return name.strip(), None
    return name[: m.start()].strip(), m.group(1)


def _read_sal_poa_rows(zf: zipfile.ZipFile) -> list[tuple[str, str, str]]:
    """Return unique (suburb_upper, state_abbr, postcode) triples."""
    with zf.open(_CORRESPONDENCE_MEMBER) as f:
        blob = f.read()
    wb = load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]

    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    try:
        i_name = header.index("SAL_NAME_2021")
        i_poa = header.index("POA_CODE_2021")
    except ValueError as exc:
        raise RuntimeError(
            f"unexpected header in {_CORRESPONDENCE_MEMBER}: {header}"
        ) from exc

    triples: set[tuple[str, str, str]] = set()
    dropped_no_state = 0
    for row in rows:
        raw_name = row[i_name]
        raw_poa = row[i_poa]
        if raw_name is None or raw_poa is None:
            continue
        postcode = str(raw_poa).strip().zfill(4)
        if len(postcode) != 4:
            continue
        suburb_mixed, suffix_state = _strip_state_suffix(str(raw_name))
        state = suffix_state or _state_from_postcode(postcode)
        if state is None:
            dropped_no_state += 1
            continue
        suburb = suburb_mixed.strip().upper()
        if not suburb:
            continue
        triples.add((suburb, state, postcode))

    if dropped_no_state:
        print(
            f"  warn: {dropped_no_state} rows dropped "
            "(postcode outside AU allocation ranges)",
            file=sys.stderr,
        )
    return sorted(triples)


def _write_sqlite(
    output: Path, triple_rows: list[tuple[str, str, str]]
) -> None:
    if output.exists():
        output.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(output) as conn:
        conn.executescript(
            """
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous  = OFF;
            PRAGMA temp_store   = MEMORY;
            CREATE TABLE street_names (
                name         TEXT NOT NULL,
                street_types TEXT NOT NULL
            );
            CREATE TABLE suburb_postcode (
                suburb   TEXT NOT NULL,
                state    TEXT NOT NULL,
                postcode TEXT NOT NULL
            );
            """
        )
        conn.executemany(
            "INSERT INTO suburb_postcode (suburb, state, postcode) VALUES (?, ?, ?)",
            triple_rows,
        )
        conn.executescript(
            """
            CREATE INDEX idx_suburb_postcode_triple
                ON suburb_postcode(suburb, state, postcode);
            """
        )
        conn.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--input", required=True, type=Path, help="ASGS correspondence ZIP"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="SQLite path"
    )
    args = parser.parse_args(argv)

    if not args.input.is_file():
        print(f"error: input not found: {args.input}", file=sys.stderr)
        return 2

    print(f"Opening {args.input} …")
    with zipfile.ZipFile(args.input, "r") as zf:
        if _CORRESPONDENCE_MEMBER not in zf.namelist():
            print(
                f"error: {_CORRESPONDENCE_MEMBER} not in zip", file=sys.stderr
            )
            return 2
        print(f"Reading {_CORRESPONDENCE_MEMBER} …")
        triples = _read_sal_poa_rows(zf)
        print(f"  {len(triples):,} unique (suburb, state, postcode) triples")

    print(f"Writing {args.output} …")
    _write_sqlite(args.output, triples)
    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(f"  wrote {size_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
