"""Run ordered SQL migrations against this project's local Compose database."""
import hashlib
from pathlib import Path

from dotenv import dotenv_values
import psycopg

ROOT = Path(__file__).resolve().parents[1]


def connect():
    env = dotenv_values(ROOT / ".env")
    return psycopg.connect(
        host="127.0.0.1", port=env.get("POSTGRES_PORT", "5432"),
        dbname="webgis_db", user="postgres", password=env["POSTGRES_PASSWORD"],
        application_name="webgis_import", connect_timeout=5, autocommit=True,
    )


def migrate(db):
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(671902)")
        db.execute("""CREATE TABLE IF NOT EXISTS public.webgis_migrations (
            filename text PRIMARY KEY, sha256 text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now())""")
        for path in sorted((ROOT / "database/migrations").glob("*.sql")):
            content = path.read_bytes().replace(b"\r\n", b"\n")
            digest = hashlib.sha256(content).hexdigest()
            row = db.execute("SELECT sha256 FROM public.webgis_migrations WHERE filename=%s",
                             (path.name,)).fetchone()
            if row:
                if row[0] != digest:
                    raise ValueError(f"Applied migration changed: {path.name}")
                continue
            db.execute(content.decode())
            db.execute("INSERT INTO public.webgis_migrations(filename,sha256) VALUES (%s,%s)",
                       (path.name, digest))
            print("Applied", path.name)


if __name__ == "__main__":
    with connect() as db:
        migrate(db)
