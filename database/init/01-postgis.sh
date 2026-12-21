#!/bin/bash
set -e

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 <<'SQL'
\getenv app_password APP_DB_PASSWORD
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE ROLE webgis_app LOGIN PASSWORD :'app_password';
SQL
