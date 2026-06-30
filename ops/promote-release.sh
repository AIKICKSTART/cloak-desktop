#!/usr/bin/env bash
# Promote a beta updater manifest to stable. Implements R3's
# beta → stable transition path per ADR-0006.
#
# Usage:
#   ops/promote-release.sh <beta-manifest> <stable-manifest>
#
# Both inputs are local file paths. The caller (typically GitHub
# Actions) is responsible for fetching the current beta manifest
# from the CDN and uploading the resulting stable manifest back.
#
# Behaviour:
#   - copy beta → stable
#   - bump nothing in the JSON; the version + signatures + URLs
#     already point at the artifacts we want stable users to consume.
#   - refuse to overwrite a stable manifest whose version is HIGHER
#     than the beta version (anti-rollback safety unless invoked with
#     --allow-downgrade).

set -euo pipefail

ALLOW_DOWNGRADE=0
ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --allow-downgrade) ALLOW_DOWNGRADE=1; shift ;;
    -*)
      echo "unknown flag: $1" >&2
      exit 1
      ;;
    *) ARGS+=("$1"); shift ;;
  esac
done

if [[ ${#ARGS[@]} -ne 2 ]]; then
  echo "usage: ops/promote-release.sh [--allow-downgrade] <beta.json> <stable.json>" >&2
  exit 1
fi

BETA="${ARGS[0]}"
STABLE="${ARGS[1]}"

if [[ ! -f "$BETA" ]]; then
  echo "error: beta manifest not found: $BETA" >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "error: 'jq' is required. Install jq and re-run." >&2
  exit 1
fi

BETA_VERSION="$(jq -r '.version' "$BETA")"
if [[ -z "$BETA_VERSION" || "$BETA_VERSION" == "null" ]]; then
  echo "error: beta manifest has no .version field" >&2
  exit 1
fi

if [[ -f "$STABLE" && "$ALLOW_DOWNGRADE" -ne 1 ]]; then
  STABLE_VERSION="$(jq -r '.version' "$STABLE")"
  if [[ -n "$STABLE_VERSION" && "$STABLE_VERSION" != "null" ]]; then
    # Use sort -V to compare semvers; promote only if beta >= stable.
    HIGHEST="$(printf '%s\n%s\n' "$STABLE_VERSION" "$BETA_VERSION" | sort -V | tail -1)"
    if [[ "$HIGHEST" != "$BETA_VERSION" ]]; then
      echo "error: stable ($STABLE_VERSION) is newer than beta ($BETA_VERSION)." >&2
      echo "       Pass --allow-downgrade explicitly if this is a rollback." >&2
      exit 1
    fi
  fi
fi

cp "$BETA" "$STABLE"
echo "ok: $STABLE now points at version $BETA_VERSION"
