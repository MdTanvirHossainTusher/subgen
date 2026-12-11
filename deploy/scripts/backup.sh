#!/usr/bin/env bash
# Database dump + the subtitle files, into deploy/backups/<timestamp>/. Keeps the last 14.
# Videos are skipped (they are temporary). Runs daily from cron (see server-setup.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
compose=(docker compose -f compose.prod.yml --env-file .env)
dir="backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$dir"
"${compose[@]}" exec -T postgres pg_dump -U subgen -d subgen --format=custom > "$dir/subgen.dump"
"${compose[@]}" exec -T api sh -c 'cd /data && find . -name "*.srt" -print0 | tar --null -czf - -T -' > "$dir/srt.tar.gz"
ls -1dt backups/*/ | tail -n +15 | xargs -r rm -rf
echo "✓ Backup in deploy/$dir"
