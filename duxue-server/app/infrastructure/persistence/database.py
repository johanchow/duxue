from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.bootstrap.settings import settings


class Base(DeclarativeBase):
    pass


def engine_options(url: str, pool_size: int, max_overflow: int) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    if pool_size < 1 or max_overflow < 0:
        raise ValueError("DB_POOL_SIZE must be positive and DB_MAX_OVERFLOW non-negative")
    return {
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_recycle": 1800,
        "pool_timeout": 10,
        "connect_args": {"connect_timeout": 3},
    }


engine = create_engine(
    settings.database_url, pool_pre_ping=True,
    **engine_options(settings.database_url, settings.db_pool_size, settings.db_max_overflow),
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
