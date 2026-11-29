"""FastAPI database dependencies."""

from collections.abc import Generator

from sqlalchemy.orm import Session

from app.db.session import create_database_engine


def get_session() -> Generator[Session, None, None]:
    """Yield a request-scoped session for the configured operational database."""

    with Session(create_database_engine()) as session:
        yield session
