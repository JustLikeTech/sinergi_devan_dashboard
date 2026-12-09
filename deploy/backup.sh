#!/usr/bin/env bash
# Daily pg_dump; the weekly offsite copy is a runbook step.
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f deploy/.env ] && { set -a; . deploy/.env; set +a; }
: "${BACKUP_DIR:=/var/backups/sawahku}"
mkdir -p "$BACKUP_DIR"

out="$BACKUP_DIR/sawahku-$(date +%Y%m%d-%H%M).dump"
docker compose -f deploy/docker-compose.yml exec -T db sh -c 'PGPASSWORD="$SAWAHKU_OWNER_PASSWORD" pg_dump -Fc -U sawahku_owner sawahku' > "$out"

find "$BACKUP_DIR" -name 'sawahku-*.dump' -mtime +14 -delete
echo "backup written: $out"
