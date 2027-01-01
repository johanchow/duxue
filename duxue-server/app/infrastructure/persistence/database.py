from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.bootstrap.settings import settings


@event.listens_for(Session, "after_flush")
def _mark_session_flushed(session: Session, _flush_context) -> None:
    session.info["_duxue_tx_dirty"] = True


@event.listens_for(Session, "do_orm_execute")
def _mark_session_direct_write(orm_execute_state) -> None:
    # Any non-SELECT statement (bulk ORM update/delete, core DML, raw SQL text())
    # may mutate state without passing through ORM flush.
    if not orm_execute_state.is_select:
        orm_execute_state.session.info["_duxue_tx_dirty"] = True


@event.listens_for(Session, "after_transaction_end")
def _clear_session_dirty_on_root_end(session: Session, transaction) -> None:
    # Only clear when the outermost root transaction ends; nested SAVEPOINT
    # commits/rollbacks must preserve outer-transaction write tracking.
    if transaction.parent is None:
        session.info["_duxue_tx_dirty"] = False


def session_has_uncommitted_writes(session: Session) -> bool:
    """Return True if the current root transaction has any pending, flushed, or SQL writes."""
    return bool(
        session.info.get("_duxue_tx_dirty")
        or session.new
        or session.dirty
        or session.deleted
    )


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
