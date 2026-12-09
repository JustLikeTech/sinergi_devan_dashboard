# Runbook

One page for the person running Sawahku on the VM. Nothing here is run by the build; every command is for the server. Never paste the contents of `deploy/.env` or `backend/.env` anywhere. Never publish port 8000: the app trusts forwarded headers from any peer, so only Caddy may reach it (ADR-0011).

## First deploy

1. Clone the repo on the VM. Create `deploy/.env` and `backend/.env` from their `.example` files, fill every `CHANGE_ME`, then `chmod 600` both. In `backend/.env` change the host in `DATABASE_URL` and `OWNER_DATABASE_URL` from `localhost` to `db`, the compose service name.
2. `docker compose -f deploy/docker-compose.yml up -d db`. The first start runs `deploy/db-init.sh`, which creates the `sawahku_owner` and `sawahku_app` roles and the database.
3. Create the schema: `docker compose -f deploy/docker-compose.yml run --rm app alembic upgrade head`.
4. Copy the model checkpoints into `backend/checkpoints/` (they are not in git).
5. Seed reference data: `docker compose -f deploy/docker-compose.yml run --rm app python -m app.cli seed`. Seed records the SHA-256 of each checkpoint it finds in `model_versions`, so copy the checkpoints first or run seed again afterwards.
6. Create the first admin from the `ADMIN_*` values: `... run --rm app python -m app.cli create-admin`.
7. `docker compose -f deploy/docker-compose.yml up -d`, then open `https://<SITE_DOMAIN>/api/health`.

## Deploy

Run `bash deploy/deploy.sh` from the repo root. It pulls, makes a backup, builds, runs migrations, starts the services and checks `/api/health`.

## Rollback

`git checkout <previous tag>` and `docker compose -f deploy/docker-compose.yml up -d --build`. Restore the pre-deploy dump (see Restore a backup) only if a migration damaged data; otherwise leave the database alone.

## Restart services

`docker compose -f deploy/docker-compose.yml restart app worker` (or `caddy`, `db`).

## Read logs

`docker compose -f deploy/docker-compose.yml logs -f app worker`. Every response carries `X-Request-ID`; search the logs for it. Only `token=` values in URLs are masked in logs (`backend/app/logmask.py`); treat logs as sensitive and do not share them.

## Restore a backup

Backups are `sawahku-YYYYMMDD-HHMM.dump` files in `BACKUP_DIR` (default `/var/backups/sawahku`, kept 14 days). To restore:

1. Stop `app` and `worker`.
2. `docker compose -f deploy/docker-compose.yml exec -T db pg_restore -U sawahku_owner -d sawahku --clean --if-exists < <dump file>`
3. Start `app` and `worker`, check `/api/health`.

TRD 10 requires one restore test into an empty database before the defense. Do it once and write down the date.

## Rotate the JWT secret

Change `JWT_SECRET` in `backend/.env`, then restart `app` and `worker`. Every session ends and all users must log in again.

## Replace a model checkpoint

Copy the new file over the old path in `backend/checkpoints/`, run `python -m app.cli seed` to record the new SHA-256 in `model_versions`, then restart `worker`. The worker also reloads a checkpoint whose modified time changed.

## Nightly cron

```
0 2 * * *  cd /srv/sawahku && bash deploy/backup.sh && docker compose -f deploy/docker-compose.yml run --rm app python -m app.cli housekeeping
```

Once a week copy the newest dump and the `storage/` volume to a second place (another machine or a cloud bucket). A backup on the same VM does not survive losing the VM.

## Daily checks

- No analysis stays `running` for more than 15 minutes (the worker checks for stale ones periodically and marks them failed).
- `/api/health` shows `"worker": "ok"`.
- Point an uptime monitor at `/api/health`.

## Change tile providers

Edit `TILE_ORIGINS` in `backend/app/middleware.py` together with the `map_tile_url` setting (default in `backend/app/services/appsettings.py`, read-only in the admin screen). The CSP `img-src` list comes from `TILE_ORIGINS`, so a provider missing there shows a blank map.

## Edit the public header or footer

Edit the files in `frontend/partials/`, then run `python scripts/sync_partials.py`. A test fails if a public page is out of sync.
