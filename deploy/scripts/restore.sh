#!/usr/bin/env bash
# Restores a backup made by backup.sh:  ./deploy/scripts/restore.sh deploy/backups/<timestamp>
set -euo pipefail
src="$(cd "${1:?usage: restore.sh <backup dir>}" && pwd)"
cd "$(dirname "$0")/.."
compose=(docker compose -f compose.prod.yml --env-file .env)
read -r -p "This replaces the current database and subtitles with $src. Type yes: " answer
[[ "$answer" == "yes" ]] || exit 1
"${compose[@]}" stop api worker
"${compose[@]}" exec -T postgres pg_restore -U subgen -d subgen --clean --if-exists < "$src/subgen.dump"
"${compose[@]}" run --rm -T --no-deps --entrypoint sh api -c 'cd /data && tar -xzf -' < "$src/srt.tar.gz"
"${compose[@]}" up -d
echo "✓ Restored $src"
