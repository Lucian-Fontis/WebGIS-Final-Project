from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore",
        secrets_dir="/auth/api" if Path("/auth/api").is_dir() else None,
    )

    db_host: str = "127.0.0.1"
    db_port: int = 5432
    db_name: str = "webgis_db"
    db_user: str = "webgis_app"
    app_db_password: SecretStr
    cors_origins: list[str] = []

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.app_db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )
