#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
set -a; . deploy/.env; set +a
COMPOSE="docker compose -f deploy/docker-compose.yml"

git pull --ff-only
bash deploy/backup.sh
$COMPOSE build
$COMPOSE run --rm app alembic upgrade head
$COMPOSE up -d
curl -fsS --retry 10 --retry-delay 3 "https://$SITE_DOMAIN/api/health"
