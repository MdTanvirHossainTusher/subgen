#!/usr/bin/env bash
# Deploys a released version from prebuilt images. The release workflow runs it over SSH after the
# images are pushed; run it by hand to go to (or back to) any release:
#
#   GHCR_TOKEN=<token with read:packages> ./deploy/scripts/release-deploy.sh 1.2.0
#
# Environment: GHCR_TOKEN / GHCR_USER (only for private images), IMAGE_PREFIX
# (ghcr.io/<owner>/subgen, default read from deploy/.env), SKIP_BACKUP=1 to skip the backup.
set -euo pipefail
VERSION="${1:?usage: release-deploy.sh <version, e.g. 1.2.0>}"
VERSION="${VERSION#v}"
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "deploy/.env is missing: install the server first (docs/deploy-oci.md)" >&2; exit 1; }

env_value() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2-; }
set_env() {
  if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else printf '%s=%s\n' "$1" "$2" >> .env; fi
}

prefix="${IMAGE_PREFIX:-}"
if [[ -z "$prefix" ]]; then
  current="$(env_value SUBGEN_API_IMAGE)"
  [[ -n "$current" ]] || { echo "Set IMAGE_PREFIX (e.g. ghcr.io/owner/subgen)" >&2; exit 1; }
  prefix="${current%-api:*}"
fi
echo "→ Deploying ${VERSION} (was: $(env_value SUBGEN_API_IMAGE || true))"

if [[ -n "${GHCR_TOKEN:-}" ]]; then
  echo "$GHCR_TOKEN" | docker login ghcr.io -u "${GHCR_USER:-x-access-token}" --password-stdin >/dev/null
  trap 'docker logout ghcr.io >/dev/null 2>&1 || true' EXIT
fi
docker pull "${prefix}-api:${VERSION}"
docker pull "${prefix}-web:${VERSION}"

if [[ "${SKIP_BACKUP:-0}" != "1" ]] && docker compose -f compose.prod.yml --env-file .env ps --status running postgres | grep -q postgres; then
  ./scripts/backup.sh
fi

set_env SUBGEN_API_IMAGE "${prefix}-api:${VERSION}"
set_env SUBGEN_WEB_IMAGE "${prefix}-web:${VERSION}"
printf '%s\n' "$VERSION" > .deployed-version
./scripts/deploy.sh
echo "✓ ${VERSION} is live"
