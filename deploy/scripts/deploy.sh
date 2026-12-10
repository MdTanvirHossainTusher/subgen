#!/usr/bin/env bash
# Starts or updates the stack: pulls the released images (or builds them here when
# SUBGEN_API_IMAGE is empty), runs the database migration, and waits until the site is healthy.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "deploy/.env is missing: run ./deploy/scripts/init-env.sh <domain>" >&2; exit 1; }
compose=(docker compose -f compose.prod.yml --env-file .env)

if grep -qE '^SUBGEN_API_IMAGE=.+' .env; then
  echo "→ Pulling images"
  "${compose[@]}" pull --quiet caddy postgres migrate api worker web
else
  echo "→ Building images on this server"
  "${compose[@]}" build migrate web
fi

echo "→ Starting"
"${compose[@]}" up -d --remove-orphans

echo "→ Waiting for the API"
for _ in $(seq 1 60); do
  if "${compose[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" 2>/dev/null; then
    echo "✓ SubGen is up"
    docker image prune -f >/dev/null 2>&1 || true
    exit 0
  fi
  sleep 3
done
echo "✗ The API did not become healthy. Logs: docker compose -f deploy/compose.prod.yml logs api migrate" >&2
exit 1
