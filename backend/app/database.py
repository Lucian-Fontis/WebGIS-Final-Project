from sqlalchemy import create_engine, text

from .config import Settings


settings = Settings()
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_timeout=3,
    connect_args={"connect_timeout": 3, "options": "-c statement_timeout=5000"},
)


def check_postgis() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT PostGIS_Version()")).scalar_one()
