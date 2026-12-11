#!/usr/bin/env bash
# Starts or updates the stack: pulls the released images (or builds them here when
# SUBGEN_API_IMAGE is empty), runs the database migration, and waits until the site is healthy.
#
# PROXY in deploy/.env picks the HTTPS entry point:
#   own    (default) SubGen's own Caddy on ports 80/443.
#   shared Another app's Caddy on this server serves SubGen (compose.shared.yml): this script
#          writes the site file to $EDGE_SITES_DIR and reloads $EDGE_CADDY.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # keeps /etc/... paths intact if run from Git Bash on Windows
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "deploy/.env is missing: run ./deploy/scripts/init-env.sh <domain>" >&2; exit 1; }

env_value() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2- || true; }
proxy="$(env_value PROXY)"; proxy="${proxy:-own}"
compose=(docker compose -f compose.prod.yml)
if [[ "$proxy" == "shared" ]]; then
  compose+=(-f compose.shared.yml)
  docker network inspect edge >/dev/null 2>&1 || docker network create edge >/dev/null
else
  export COMPOSE_PROFILES=own-proxy
fi
compose+=(--env-file .env)

if [[ -n "$(env_value SUBGEN_API_IMAGE)" ]]; then
  echo "→ Pulling images"
  "${compose[@]}" pull --quiet
else
  echo "→ Building images on this server"
  "${compose[@]}" build migrate web
fi

echo "→ Starting"
"${compose[@]}" up -d --remove-orphans

echo "→ Waiting for the API"
healthy=0
for _ in $(seq 1 60); do
  if "${compose[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" 2>/dev/null; then
    healthy=1; break
  fi
  sleep 3
done
if [[ "$healthy" != 1 ]]; then
  echo "✗ The API did not become healthy. Logs: docker compose -f deploy/compose.prod.yml logs api migrate" >&2
  exit 1
fi

if [[ "$proxy" == "shared" ]]; then
  domain="$(env_value DOMAIN)"; max_mb="$(env_value MAX_UPLOAD_MB)"; max_mb="${max_mb:-4096}"
  sites="$(env_value EDGE_SITES_DIR)"; sites="${sites:-/opt/edge/sites}"
  caddy="$(env_value EDGE_CADDY)"; caddy="${caddy:-erp-caddy}"
  [[ -d "$sites" ]] || sudo install -d -o "$(id -u)" -g "$(id -g)" "$sites"
  site="$sites/subgen.caddy"
  new="$(mktemp)"
  cat > "$new" <<CADDY
# Written by SubGen's deploy/scripts/deploy.sh; changes here are overwritten on the next deploy.
$domain {
	encode zstd gzip
	header {
		Strict-Transport-Security "max-age=31536000; includeSubDomains"
		X-Content-Type-Options nosniff
		-Server
	}
	# The API directly: multi-GB uploads stream to it without passing through Node.
	handle /api/* {
		request_body {
			max_size ${max_mb}MB
		}
		reverse_proxy subgen-api:8000
	}
	handle {
		reverse_proxy subgen-web:3000
	}
}

www.$domain {
	redir https://$domain{uri} permanent
}
CADDY
  if ! cmp -s "$new" "$site"; then
    echo "→ Updating the site in $caddy"
    cp "$new" "$site"
    docker exec "$caddy" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
  fi
  rm -f "$new"
fi

docker image prune -f >/dev/null 2>&1 || true
echo "✓ SubGen is up ($proxy proxy)"
