"""Local environment configuration.

Only the ignored project-root .env file may contain the database password.
"""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Settings shared by the API, migrations, and tests."""

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: str
    postgres_db: str
    test_postgres_db: str
    solana_rpc_url: str = "http://127.0.0.1:9909"
    onchain_ai_poll_seconds: int = Field(default=15, gt=0)
    solana_program_id: str = "489pznKdyZt6Z4C2tHy8GNrPmzYipAUnPSzTtGgV5NAv"

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
