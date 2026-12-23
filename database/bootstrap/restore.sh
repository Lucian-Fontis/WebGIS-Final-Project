#!/bin/bash
set -euo pipefail
export PGHOST=db PGUSER=postgres PGDATABASE=webgis_db
PGPASSWORD="$(cat /auth/db/password)"
export PGPASSWORD
psql_cmd=(psql -X -v ON_ERROR_STOP=1 -q)
case "${WEBGIS_DATA_MODE:-auto}" in
    manual) echo 'Manual mode: keeping the database as-is.'; exit 0 ;;
    auto) ;;
    *) echo 'WEBGIS_DATA_MODE must be auto or manual.' >&2; exit 1 ;;
esac

cd /data
raster=processed/lulc/kalimantan_2020.tif
dump=team/webgis_db.dump
state=$("${psql_cmd[@]}" -Atc "
    SELECT CASE
        WHEN to_regclass('catalog.imports') IS NOT NULL THEN 'existing'
        WHEN to_regclass('public.webgis_migrations') IS NOT NULL
          OR EXISTS (SELECT FROM pg_namespace WHERE nspname IN ('spatial','catalog','economic'))
          THEN 'partial'
        ELSE 'empty' END")

if [[ $state == partial ]]; then
    echo 'Existing project objects found. No data overwritten. See README for manual mode.' >&2
    exit 1
fi
if [[ $state == existing ]]; then
    echo 'Existing database detected. Skipping restore.'
    expected=$("${psql_cmd[@]}" -Atc "SELECT sha256 FROM catalog.rasters WHERE id='hybrid_2020'")
    [[ -n $expected ]] || { echo 'Incomplete data. See README for manual mode.' >&2; exit 1; }
    printf '%s  %s\n' "$expected" "$raster" | sha256sum --check -
    "${psql_cmd[@]}" -f /bootstrap/verify.sql
    exit 0
fi
if [[ ! -s $dump || ! -s $raster ]]; then
    echo 'Team data missing. Put the shared ZIP in data/team/ and run docker compose up -d --build again.' >&2
    exit 1
fi
sha256sum --check /bootstrap/team.sha256
echo 'Restoring the project tables, spatial indexes and costs...'
# Explicit COMMIT is sent only after pg_restore finishes and all checks pass.
# A truncated stream, SQL error, or interrupted container rolls back the transaction.
{
    echo 'BEGIN;'
    echo 'SELECT pg_advisory_xact_lock(671903);'
    echo 'CREATE SCHEMA spatial; CREATE SCHEMA economic; CREATE SCHEMA catalog;'
    pg_restore --exit-on-error --no-owner --no-privileges --file=- "$dump" || exit 1
    # pg_restore empties search_path. PostGIS functions live in public.
    echo 'RESET search_path;'
    echo 'GRANT USAGE ON SCHEMA spatial, catalog, economic TO webgis_app;'
    echo 'GRANT SELECT ON ALL TABLES IN SCHEMA spatial, catalog, economic TO webgis_app;'
    echo '\i /bootstrap/verify.sql'
    echo 'COMMIT;'
} | "${psql_cmd[@]}"
"${psql_cmd[@]}" -c 'ANALYZE;'
echo 'Team snapshot restored and verified.'
