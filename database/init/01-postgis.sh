#!/bin/bash
set -e

APP_DB_PASSWORD="$(cat /auth/api/app_db_password)"
export APP_DB_PASSWORD

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 <<'SQL'
\getenv app_password APP_DB_PASSWORD
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE ROLE webgis_app LOGIN PASSWORD :'app_password';
SQL
