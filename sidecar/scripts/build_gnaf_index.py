"""Build the compiled G-NAF rejection/locality SQLite from a Geoscape PSV dump.

Input:  the ``g-naf_<release>_allstates_gda94_psv_<n>.zip`` as published
        on data.gov.au under the Open G-NAF licence (CC BY 4.0 style
        terms per the Open G-NAF EULA).

Output: a SQLite file with the two tables consumed by
        ``sidecar/app/services/entity_generators/gnaf_address.py``::

            CREATE TABLE street_names (
                name         TEXT NOT NULL,
                street_types TEXT NOT NULL   -- JSON array of type codes
            );
            CREATE TABLE suburb_postcode (
                suburb   TEXT NOT NULL,      -- locality name, uppercase
                state    TEXT NOT NULL,      -- 2-3 letter abbreviation
                postcode TEXT NOT NULL       -- 4-digit
            );

Policy rationale — **we retain only the columns necessary for PC-1**.
The rejection index needs the set of real street names so that a
synthetic stem drawn from ``data/org_stems.json`` can be asserted
not-in-register. The locality table needs real (suburb, state,
postcode) triples so the address generator emits "Sydney NSW 2000"
rather than "Sydney VIC 3000". We deliberately drop ADDRESS_DETAIL,
geocodes, mesh blocks, and every column not needed by the two target
tables — so the index itself carries no information about any
specific address or occupant.

Run from the repo root::

    python sidecar/scripts/build_gnaf_index.py \\
        --input  sidecar/data/raw/gnaf/g-naf_feb26_allstates_gda94_psv_1022.zip \\
        --output sidecar/data/gnaf_index.sqlite
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
import zipfile
from collections import defaultdict
from pathlib import Path


_STATES = ("ACT", "NSW", "NT", "OT", "QLD", "SA", "TAS", "VIC", "WA")

# The release-name segment ("FEBRUARY 2026") changes per quarter, so
# discover the Standard/ directory rather than hardcoding a release.
_STANDARD_SUFFIX_RE = re.compile(
    r"^G-NAF/G-NAF [A-Z]+ \d{4}/Standard/(?P<state>[A-Z]+)_(?P<table>[A-Z_]+)_psv\.psv$"
)


def _zip_entries_by_table(zf: zipfile.ZipFile) -> dict[tuple[str, str], str]:
    """Return {(state, table): zip_member_path} for every standard PSV."""
    out: dict[tuple[str, str], str] = {}
    for name in zf.namelist():
        m = _STANDARD_SUFFIX_RE.match(name)
        if not m:
            continue
        state, table = m.group("state"), m.group("table")
        if state in _STATES:
            out[(state, table)] = name
    return out


def _open_psv(zf: zipfile.ZipFile, member: str) -> csv.DictReader:
    stream = io.TextIOWrapper(zf.open(member, "r"), encoding="utf-8", newline="")
    return csv.DictReader(stream, delimiter="|")


def _state_abbreviations(
    zf: zipfile.ZipFile, entries: dict[tuple[str, str], str]
) -> dict[str, str]:
    """STATE_PID → STATE_ABBREVIATION across all per-state STATE files."""
    abbr: dict[str, str] = {}
    for state in _STATES:
        member = entries.get((state, "STATE"))
        if member is None:
            continue
        for row in _open_psv(zf, member):
            if row["DATE_RETIRED"]:
                continue
            abbr[row["STATE_PID"]] = row["STATE_ABBREVIATION"]
    return abbr


def _build_street_names(
    zf: zipfile.ZipFile, entries: dict[tuple[str, str], str]
) -> list[tuple[str, str]]:
    """(name_upper, json_array_of_type_codes) — rejection set."""
    types_by_name: dict[str, set[str]] = defaultdict(set)

    def _ingest(member: str) -> None:
        for row in _open_psv(zf, member):
            if row["DATE_RETIRED"]:
                continue
            name = (row.get("STREET_NAME") or "").strip().upper()
            if not name:
                continue
            stype = (row.get("STREET_TYPE_CODE") or "").strip().upper()
            if stype:
                types_by_name[name].add(stype)
            else:
                types_by_name[name]  # seed without type

    for state in _STATES:
        for table in ("STREET_LOCALITY", "STREET_LOCALITY_ALIAS"):
            member = entries.get((state, table))
            if member is not None:
                _ingest(member)

    return sorted(
        (name, json.dumps(sorted(types))) for name, types in types_by_name.items()
    )


def _build_locality_map(
    zf: zipfile.ZipFile,
    entries: dict[tuple[str, str], str],
    state_pid_to_abbr: dict[str, str],
) -> dict[str, tuple[str, str]]:
    """LOCALITY_PID -> (locality_name_upper, state_abbr)."""
    out: dict[str, tuple[str, str]] = {}
    for state in _STATES:
        member = entries.get((state, "LOCALITY"))
        if member is None:
            continue
        for row in _open_psv(zf, member):
            if row["DATE_RETIRED"]:
                continue
            pid = (row.get("LOCALITY_PID") or "").strip()
            name = (row.get("LOCALITY_NAME") or "").strip().upper()
            state_abbr = state_pid_to_abbr.get(
                (row.get("STATE_PID") or "").strip(), ""
            )
            if pid and name and state_abbr:
                out[pid] = (name, state_abbr)
    return out


def _build_suburb_postcode(
    zf: zipfile.ZipFile,
    entries: dict[tuple[str, str], str],
    locality_pid_map: dict[str, tuple[str, str]],
) -> list[tuple[str, str, str]]:
    """Unique (suburb_upper, state_abbr, postcode) triples.

    Postcodes are not carried on LOCALITY.PRIMARY_POSTCODE (often null)
    nor on LOCALITY_ALIAS.POSTCODE (entirely null in recent releases).
    The authoritative locality -> postcode mapping lives in
    ADDRESS_DETAIL, so we stream the per-state ADDRESS_DETAIL PSVs
    keeping only (LOCALITY_PID, POSTCODE) and join in-memory against
    the LOCALITY map for (name, state).
    """
    triples: set[tuple[str, str, str]] = set()
    for state in _STATES:
        member = entries.get((state, "ADDRESS_DETAIL"))
        if member is None:
            continue
        for row in _open_psv(zf, member):
            if row["DATE_RETIRED"]:
                continue
            pid = (row.get("LOCALITY_PID") or "").strip()
            postcode = (row.get("POSTCODE") or "").strip()
            if not (pid and postcode):
                continue
            pair = locality_pid_map.get(pid)
            if pair is None:
                continue
            name, state_abbr = pair
            triples.add((name, state_abbr, postcode))
    return sorted(triples)


def _write_sqlite(
    output: Path,
    street_rows: list[tuple[str, str]],
    triple_rows: list[tuple[str, str, str]],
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
            "INSERT INTO street_names (name, street_types) VALUES (?, ?)",
            street_rows,
        )
        conn.executemany(
            "INSERT INTO suburb_postcode (suburb, state, postcode) VALUES (?, ?, ?)",
            triple_rows,
        )
        conn.executescript(
            """
            CREATE INDEX idx_street_names_name ON street_names(name);
            CREATE INDEX idx_suburb_postcode_triple
                ON suburb_postcode(suburb, state, postcode);
            """
        )
        conn.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", required=True, type=Path, help="G-NAF PSV ZIP")
    parser.add_argument("--output", required=True, type=Path, help="SQLite path")
    args = parser.parse_args(argv)

    if not args.input.is_file():
        print(f"error: input not found: {args.input}", file=sys.stderr)
        return 2

    print(f"Opening {args.input} …")
    with zipfile.ZipFile(args.input, "r") as zf:
        entries = _zip_entries_by_table(zf)
        print(f"  {len(entries)} per-state PSV entries")

        print("Building state_pid -> abbreviation map …")
        abbr = _state_abbreviations(zf, entries)
        print(f"  {len(abbr)} state PIDs")

        print("Building street_names rejection index …")
        street_rows = _build_street_names(zf, entries)
        print(f"  {len(street_rows):,} unique street names")

        print("Building LOCALITY_PID -> (name, state) map …")
        locality_map = _build_locality_map(zf, entries, abbr)
        print(f"  {len(locality_map):,} localities")

        print("Building suburb_postcode locality index (streaming ADDRESS_DETAIL) …")
        triple_rows = _build_suburb_postcode(zf, entries, locality_map)
        print(f"  {len(triple_rows):,} unique (suburb, state, postcode) triples")

    print(f"Writing {args.output} …")
    _write_sqlite(args.output, street_rows, triple_rows)
    size_mb = args.output.stat().st_size / (1024 * 1024)
    print(f"  wrote {size_mb:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
