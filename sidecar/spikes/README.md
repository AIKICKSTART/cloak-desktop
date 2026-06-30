# L3 Edge-Model Spike

Phase 0 of the [`stateful-roaming-pillow`](../../../../.claude/plans/stateful-roaming-pillow.md) plan.

**Goal:** GO / NO-GO on running a Google Gemma edge model CPU-only on the IONOS VPS as a replacement for the remote NVIDIA L3 synthesis call.

**Not production code.** Lives in `sidecar/spikes/`, never imported by `app/*`.

---

## Run order

### 1. On the VPS — install Ollama and pull the candidate model

```bash
# SSH to 198.251.77.194, then:
curl -fsSL https://ollama.com/install.sh | sh
sudo systemctl enable --now ollama

# Confirm it binds loopback only (this is the default, but verify):
ss -tlnp | grep 11434
# Expect: 127.0.0.1:11434 ... — NOT 0.0.0.0:11434

# If it binds 0.0.0.0, force loopback:
sudo systemctl edit ollama
# Add:
#   [Service]
#   Environment="OLLAMA_HOST=127.0.0.1:11434"
# Then:
sudo systemctl restart ollama

# First candidate:
ollama pull gemma3:270m
```

### 2. On the VPS — copy and run the probe

```bash
# From the repo root on VPS:
cd /path/to/Cloak-for-Acrobat
pip install 'openai>=1.0'  # if the sidecar venv isn't already active
python -m sidecar.spikes.l3_edge_probe | tee sidecar/spikes/l3_edge_probe_run.jsonl
```

Environment overrides:

```bash
L3_PROBE_MODEL=gemma3:1b python -m sidecar.spikes.l3_edge_probe
L3_PROBE_BASE_URL=http://127.0.0.1:11434/v1 python -m sidecar.spikes.l3_edge_probe
```

### 3. Write the verdict

Fill in `l3_edge_probe_report.md` with the summary JSON + per-case review.
Gate from the plan:

| Gate       | Pass condition                                 |
|------------|------------------------------------------------|
| Latency    | median total ≤ 1500 ms AND max ≤ 5000 ms       |
| Quality    | ≥ 8 / 10 outputs well-formed, no original leak |
| Stability  | zero errors across 10 calls                    |

All three = **GO** → proceed to Phase 1 design plan.
Quality fails / latency passes → retry with `gemma3:1b`, same probe.
Latency fails → stop, hardware gap, report to user.

---

## What "well-formed" means in the probe

A per-type loose check in `_well_formed()`:

- `person_name` — alphabetic with a space (first + last)
- `org_name` — 2–8 tokens
- `au_address` — contains digits and ≥ 3 tokens
- `email` — has `@` and a dot in domain half
- `phone_intl` — ≥ 9 digits
- `card_16` — exactly 16 digits
- `iso_date` — length ≥ 8 with ≥ 2 hyphens
- `medicare` / `bsb` / `tfn` — digit-count guards

Plus two cross-cutting rejects:
- `leaked_original` — the original value appears in the output (case-insensitive substring)
- `has_preamble` — output starts with "Sure / Here / Of course / ..." or contains a blank line

---

## Trust boundary note

The probe sends BOTH the placeholder type AND the original value to the model.
This is only safe because Ollama binds `127.0.0.1:11434` on the VPS — the
loopback check above is mandatory, not optional. The original never leaves
the VPS.

If Phase 1 ships, the same loopback discipline applies.

---

## Phase 5 edge-LLM org synthesis — FULLY SUPERSEDED (2026-04-24)

Narrow-scope edge dispatch (`L3_BACKEND=edge` → Ollama `nemotron-mini` for
organisation synthesis) shipped briefly and was removed in the deterministic
engine plan, Phase 0.2. The `synthesizer_edge` module, the `L3_BACKEND` /
`L3_EDGE_*` env knobs, and the `phi_mapper` dispatch block are all gone.

Organisation synthesis — and every other entity-type synthesis — now routes
through the dataset-backed registry in `app/services/entity_generators/`:

| Entity type          | Primary generator (when data file present)          | Data file(s)                                              |
|----------------------|-----------------------------------------------------|-----------------------------------------------------------|
| `address`            | `gnaf_address.GnafAddressGenerator`                 | `$GNAF_INDEX_PATH` (operator-built, gitignored)           |
| `organization`       | `org_patterned.OrgPatternedGenerator`               | `data/org_stems.json`, `data/org_suffix_distribution.json` |
| `account`            | `account_bsb.AccountBsbGenerator` (shape-aware)     | `data/bsb_directory.json`                                 |
| `tax_id` / `business_id` / `health_id` / `acn` | `au_id.AuIdentifierGenerator` | pure-stdlib checksum closures, no data file               |
| `person`             | `person_au.PersonAuGenerator`                       | `data/aec_given_name_freq.json`, `data/au_surname_freq.json` |
| everything else      | `legacy_faker` fallback                              | —                                                         |

Every primary is guarded by `try_load()` — remove the data file and the slot
falls back to `legacy_faker` with no code change. No cloud calls on the
redaction path.

The sections above (probe scripts, loopback note) remain for historical
context only. Do not wire them into production — there is no `L3_BACKEND`
setting to toggle.
