#!/usr/bin/env bash
# Creates roles, databases and extensions. Run by the db container on first start and by CI.
# The body is a subshell so strict mode cannot leak if the entrypoint sources this file.
(
set -euo pipefail

PSQL_USER="${POSTGRES_USER:-postgres}"
: "${SAWAHKU_OWNER_PASSWORD:?SAWAHKU_OWNER_PASSWORD is required}"
: "${SAWAHKU_APP_PASSWORD:?SAWAHKU_APP_PASSWORD is required}"

psql_run() { psql -v ON_ERROR_STOP=1 -U "$PSQL_USER" "$@"; }

# psql reads the passwords from its environment (\getenv), so they never appear in argv or output.
psql_run -d postgres <<'SQL'
\getenv owner_pw SAWAHKU_OWNER_PASSWORD
\getenv app_pw SAWAHKU_APP_PASSWORD
SELECT 'CREATE ROLE sawahku_owner LOGIN NOSUPERUSER NOCREATEDB PASSWORD ' || quote_literal(:'owner_pw')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sawahku_owner')
\gexec
SELECT 'CREATE ROLE sawahku_app LOGIN NOSUPERUSER NOCREATEDB PASSWORD ' || quote_literal(:'app_pw')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sawahku_app')
\gexec
SQL

databases=(sawahku)
if [ "${SAWAHKU_CREATE_TEST_DB:-0}" = "1" ]; then databases+=(sawahku_test); fi

for db in "${databases[@]}"; do
  psql_run -d postgres -v db="$db" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER sawahku_owner', :'db')
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db')
\gexec
SQL
  psql_run -d "$db" <<'SQL'
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS citext;
SQL
done
)
