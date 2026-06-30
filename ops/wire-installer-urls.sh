#!/usr/bin/env bash
# Sync the LP env vars to point at a freshly-published GitHub Release.
# Implements UltraPlan v0.2.0 R9 (ADR-0006 / backlog L4 dependency).
#
# Usage:
#   ops/wire-installer-urls.sh \
#     --tag desktop-v0.2.0 \
#     --vercel-project-id prj_xxx \
#     --version 0.2.0 \
#     --release-notes-url https://github.com/.../releases/tag/desktop-v0.2.0 \
#     [--smoke-host https://cloak-acrobat.verridian.ai]
#
# Required env:
#   GH_TOKEN         (or GITHUB_TOKEN) — gh CLI auth for fetching the
#                    release asset list + downloading installers.
#   VERCEL_TOKEN     — Vercel REST API token with project-write scope.
#
# Optional env:
#   VERCEL_TEAM_ID   — only needed for team-owned projects.
#
# Behaviour:
#   1. Snapshots the current Vercel env vars for the touched keys
#      (rollback set saved to ./.wire-rollback.json).
#   2. Picks the canonical installer per platform from the release
#      asset list. Patterns:
#        windows  → matches the MSI (`.msi`); falls back to NSIS
#                   `*-setup.exe`, then any `.exe`.
#        macos    → matches the .dmg.
#        linux    → matches the .AppImage.
#   3. For each picked asset: streams it through `sha256sum` to
#      compute the digest (we do NOT trust an attached SHA256SUMS
#      file the same release built — re-hashing locally guards
#      against asset-corruption between upload and consumption).
#   4. PATCHes the matching `NEXT_PUBLIC_CLOAK_*` env vars on the
#      Vercel project: VERSION, RELEASE_DATE, RELEASE_NOTES_URL, and
#      per-platform URL / SHA256 / SIZE.
#   5. Triggers a Vercel redeploy and polls the deployment status
#      until READY (or fails after 15 min).
#   6. Smoke-tests the LP: HEAD the new installer URLs, expect 200 +
#      Content-Length matching SIZE. Asserts at least one platform's
#      page-rendered URL appears in the LP HTML.
#   7. On any failure inside (4)-(6): restores the rollback snapshot
#      and re-deploys.
#
# Note: this script does NOT publish the updater manifest to
#       releases.verridian.ai. That hosting bucket is provisioned
#       separately (ops/build-updater-manifest.sh assembles the JSON;
#       a follow-up step uploads it).

set -euo pipefail

TAG=""
VERCEL_PROJECT_ID=""
VERSION=""
RELEASE_NOTES_URL=""
SMOKE_HOST="${SMOKE_HOST:-https://cloak-acrobat.verridian.ai}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag)                TAG="$2"; shift 2 ;;
    --vercel-project-id)  VERCEL_PROJECT_ID="$2"; shift 2 ;;
    --version)            VERSION="$2"; shift 2 ;;
    --release-notes-url)  RELEASE_NOTES_URL="$2"; shift 2 ;;
    --smoke-host)         SMOKE_HOST="$2"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
done

: "${TAG:?--tag required}"
: "${VERCEL_PROJECT_ID:?--vercel-project-id required}"
: "${VERSION:?--version required}"
: "${RELEASE_NOTES_URL:?--release-notes-url required}"

if [[ -z "${VERCEL_TOKEN:-}" ]]; then
  echo "error: VERCEL_TOKEN env required" >&2
  exit 1
fi

if [[ -z "${GH_TOKEN:-}" && -z "${GITHUB_TOKEN:-}" ]]; then
  echo "error: GH_TOKEN or GITHUB_TOKEN env required" >&2
  exit 1
fi

for cmd in gh jq curl sha256sum; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "error: required tool '$cmd' not on PATH" >&2
    exit 1
  fi
done

VERCEL_API="https://api.vercel.com"
TEAM_QS=""
if [[ -n "${VERCEL_TEAM_ID:-}" ]]; then
  TEAM_QS="?teamId=$VERCEL_TEAM_ID"
fi

vercel_request() {
  local method="$1"
  local path="$2"
  local body="${3:-}"

  local url="${VERCEL_API}${path}"
  if [[ "$path" != *"?"* ]]; then
    url+="$TEAM_QS"
  elif [[ -n "$TEAM_QS" ]]; then
    url+="${TEAM_QS#?}&"
  fi

  if [[ -n "$body" ]]; then
    curl --fail --silent --show-error \
      -X "$method" "$url" \
      -H "Authorization: Bearer $VERCEL_TOKEN" \
      -H "Content-Type: application/json" \
      --data "$body"
  else
    curl --fail --silent --show-error \
      -X "$method" "$url" \
      -H "Authorization: Bearer $VERCEL_TOKEN"
  fi
}

snapshot_env() {
  local keys_json="$1"
  vercel_request GET "/v10/projects/$VERCEL_PROJECT_ID/env" \
    | jq --argjson keys "$keys_json" '
        [ .envs[] | select(.key as $k | $keys | index($k))
                  | { key, value, target } ]
      '
}

set_env() {
  local key="$1"
  local value="$2"
  local body
  body=$(jq -nc \
    --arg key "$key" \
    --arg value "$value" \
    '{ key: $key, value: $value, type: "plain", target: ["production","preview"] }')
  # Try update; if 404 (key missing), POST it instead.
  if vercel_request PATCH "/v10/projects/$VERCEL_PROJECT_ID/env/$key" "$body" >/dev/null 2>&1; then
    return 0
  fi
  vercel_request POST "/v10/projects/$VERCEL_PROJECT_ID/env" "$body" >/dev/null
}

trigger_deploy() {
  local payload
  payload=$(jq -nc \
    --arg name "cloak-lp" \
    --arg ref "main" \
    '{ name: $name, target: "production", gitSource: { type: "github", ref: $ref } }')
  vercel_request POST "/v13/deployments" "$payload" \
    | jq -r '.id // empty'
}

wait_for_deploy() {
  local deployment_id="$1"
  local deadline=$(( $(date +%s) + 900 ))   # 15 minutes
  while [[ $(date +%s) -lt $deadline ]]; do
    local state
    state=$(vercel_request GET "/v13/deployments/$deployment_id" | jq -r '.readyState // .status // empty')
    case "$state" in
      READY)            return 0 ;;
      ERROR|CANCELED)   echo "deploy $deployment_id ended in state $state" >&2; return 1 ;;
      *)                sleep 10 ;;
    esac
  done
  echo "deploy $deployment_id timed out after 15 min" >&2
  return 1
}

pick_asset_for_platform() {
  local platform="$1"
  local assets_json="$2"
  local pattern fallback_pattern
  case "$platform" in
    windows) pattern='\.msi$';            fallback_pattern='-setup\.exe$|\.exe$' ;;
    macos)   pattern='\.dmg$';            fallback_pattern='' ;;
    linux)   pattern='\.AppImage$';       fallback_pattern='\.deb$' ;;
    *) echo "unknown platform $platform" >&2; return 1 ;;
  esac
  local match
  match=$(echo "$assets_json" | jq -c --arg p "$pattern" '
    .assets[] | select(.name | test($p))
              | { name, url: .browser_download_url, size }
  ' | head -1)
  if [[ -z "$match" && -n "$fallback_pattern" ]]; then
    match=$(echo "$assets_json" | jq -c --arg p "$fallback_pattern" '
      .assets[] | select(.name | test($p))
                | { name, url: .browser_download_url, size }
    ' | head -1)
  fi
  if [[ -z "$match" ]]; then
    echo "error: no $platform asset found in release $TAG" >&2
    return 1
  fi
  echo "$match"
}

compute_sha256() {
  local url="$1"
  local tmp
  tmp=$(mktemp)
  trap 'rm -f "$tmp"' RETURN
  curl --fail --silent --location --output "$tmp" "$url"
  sha256sum "$tmp" | awk '{print $1}'
}

smoke_test() {
  local url="$1"
  local expected_size="$2"
  local size
  size=$(curl --fail --silent --location --head -o /dev/null -w '%{size_download}\n%{http_code}' "$url")
  # Note: HEAD returns Content-Length via -w '%{size_download}'? No — for HEAD,
  # size_download is the body size which is 0. Use --output to a temp + measure.
  local tmp; tmp=$(mktemp); trap 'rm -f "$tmp"' RETURN
  if ! curl --fail --silent --location --output "$tmp" "$url"; then
    return 1
  fi
  local actual; actual=$(stat -c '%s' "$tmp" 2>/dev/null || stat -f '%z' "$tmp")
  if [[ "$actual" != "$expected_size" ]]; then
    echo "size mismatch for $url: expected $expected_size, got $actual" >&2
    return 1
  fi
}

restore_rollback() {
  local snapshot="$1"
  if [[ ! -s "$snapshot" ]]; then
    echo "error: no rollback snapshot to restore" >&2
    return 1
  fi
  local count
  count=$(jq 'length' "$snapshot")
  echo "rolling back $count env vars from $snapshot"
  jq -c '.[]' "$snapshot" | while read -r entry; do
    local key value
    key=$(echo "$entry" | jq -r '.key')
    value=$(echo "$entry" | jq -r '.value')
    set_env "$key" "$value"
  done
  local roll_id
  roll_id=$(trigger_deploy)
  if [[ -n "$roll_id" ]]; then
    wait_for_deploy "$roll_id" || true
  fi
}

# ───── main ────────────────────────────────────────────────────────────

ASSETS_JSON=$(gh release view "$TAG" --json assets)
RELEASE_DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)

declare -A PLATFORM_URL PLATFORM_SHA PLATFORM_SIZE
for platform in windows macos linux; do
  asset=$(pick_asset_for_platform "$platform" "$ASSETS_JSON")
  PLATFORM_URL[$platform]=$(echo "$asset" | jq -r '.url')
  PLATFORM_SIZE[$platform]=$(echo "$asset" | jq -r '.size')
  echo "computing sha256 for $platform asset..."
  PLATFORM_SHA[$platform]=$(compute_sha256 "${PLATFORM_URL[$platform]}")
  echo "  url:   ${PLATFORM_URL[$platform]}"
  echo "  size:  ${PLATFORM_SIZE[$platform]}"
  echo "  sha256: ${PLATFORM_SHA[$platform]}"
done

KEYS=(
  NEXT_PUBLIC_CLOAK_VERSION
  NEXT_PUBLIC_CLOAK_RELEASE_DATE
  NEXT_PUBLIC_CLOAK_RELEASE_NOTES_URL
  NEXT_PUBLIC_CLOAK_WINDOWS_URL
  NEXT_PUBLIC_CLOAK_WINDOWS_SHA256
  NEXT_PUBLIC_CLOAK_WINDOWS_SIZE
  NEXT_PUBLIC_CLOAK_MACOS_URL
  NEXT_PUBLIC_CLOAK_MACOS_SHA256
  NEXT_PUBLIC_CLOAK_MACOS_SIZE
  NEXT_PUBLIC_CLOAK_LINUX_URL
  NEXT_PUBLIC_CLOAK_LINUX_SHA256
  NEXT_PUBLIC_CLOAK_LINUX_SIZE
)

KEYS_JSON=$(printf '%s\n' "${KEYS[@]}" | jq -Rs 'split("\n") | map(select(. != ""))')
ROLLBACK_FILE=".wire-rollback.json"
echo "==> snapshotting ${#KEYS[@]} env vars to $ROLLBACK_FILE"
snapshot_env "$KEYS_JSON" > "$ROLLBACK_FILE"

trap 'rc=$?; if [[ $rc -ne 0 ]]; then echo "wire-installer-urls FAILED — restoring rollback"; restore_rollback "$ROLLBACK_FILE" || true; fi; exit $rc' EXIT

echo "==> setting env vars"
set_env NEXT_PUBLIC_CLOAK_VERSION "$VERSION"
set_env NEXT_PUBLIC_CLOAK_RELEASE_DATE "$RELEASE_DATE"
set_env NEXT_PUBLIC_CLOAK_RELEASE_NOTES_URL "$RELEASE_NOTES_URL"
set_env NEXT_PUBLIC_CLOAK_WINDOWS_URL    "${PLATFORM_URL[windows]}"
set_env NEXT_PUBLIC_CLOAK_WINDOWS_SHA256 "${PLATFORM_SHA[windows]}"
set_env NEXT_PUBLIC_CLOAK_WINDOWS_SIZE   "${PLATFORM_SIZE[windows]}"
set_env NEXT_PUBLIC_CLOAK_MACOS_URL    "${PLATFORM_URL[macos]}"
set_env NEXT_PUBLIC_CLOAK_MACOS_SHA256 "${PLATFORM_SHA[macos]}"
set_env NEXT_PUBLIC_CLOAK_MACOS_SIZE   "${PLATFORM_SIZE[macos]}"
set_env NEXT_PUBLIC_CLOAK_LINUX_URL  "${PLATFORM_URL[linux]}"
set_env NEXT_PUBLIC_CLOAK_LINUX_SHA256 "${PLATFORM_SHA[linux]}"
set_env NEXT_PUBLIC_CLOAK_LINUX_SIZE "${PLATFORM_SIZE[linux]}"

echo "==> triggering Vercel redeploy"
DEPLOY_ID=$(trigger_deploy)
if [[ -z "$DEPLOY_ID" ]]; then
  echo "error: failed to trigger deployment" >&2
  exit 1
fi
echo "deployment id: $DEPLOY_ID"

echo "==> waiting for deployment to be READY"
wait_for_deploy "$DEPLOY_ID"

echo "==> smoke-testing installer URLs"
for platform in windows macos linux; do
  echo "  $platform"
  smoke_test "${PLATFORM_URL[$platform]}" "${PLATFORM_SIZE[$platform]}"
done

echo "==> smoke-testing LP HTML for at least one installer URL"
LP_HTML=$(curl --fail --silent --location "$SMOKE_HOST")
HIT=0
for platform in windows macos linux; do
  if grep -F -- "${PLATFORM_URL[$platform]}" >/dev/null 2>&1 <<<"$LP_HTML"; then
    HIT=1
    break
  fi
done
if [[ "$HIT" -eq 0 ]]; then
  echo "error: none of the installer URLs appear in $SMOKE_HOST" >&2
  exit 1
fi

trap - EXIT
rm -f "$ROLLBACK_FILE"
echo "ok: $TAG installer URLs wired into $VERCEL_PROJECT_ID; LP redeployed and smoke-tested."
