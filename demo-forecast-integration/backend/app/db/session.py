"""SQLAlchemy engine construction for application and Alembic use."""

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine

from app.core.config import settings


def database_url(database_name: str | None = None) -> URL:
    """Build a URL without placing the local password in source control."""

    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database_name or settings.postgres_db,
    )


def create_database_engine(database_name: str | None = None) -> Engine:
    """Create a PostgreSQL engine for the selected local database."""

    return create_engine(database_url(database_name), pool_pre_ping=True)
