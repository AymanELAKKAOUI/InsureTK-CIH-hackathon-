from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterator

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from app import models
from app.config import settings

engine = create_engine(settings.database_url, connect_args={"check_same_thread": False, "timeout": 15})


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):
    # WAL + NORMAL sync: commits are ~100x faster on Windows, still crash-safe enough for a demo ledger.
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    # Demo database: if an older schema is on disk, rebuild it (no migrations in the MVP).
    from sqlalchemy import inspect

    insp = inspect(engine)
    for table in SQLModel.metadata.sorted_tables:
        cols = {c["name"] for c in insp.get_columns(table.name)}
        if not {c.name for c in table.columns} <= cols:
            reset_db()
            return


def reset_db() -> None:
    engine.dispose()
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def kv_get(session: Session, key: str, default: str = "") -> str:
    row = session.get(models.KV, key)
    return row.value if row else default


def kv_set(session: Session, key: str, value: str) -> None:
    row = session.get(models.KV, key) or models.KV(key=key)
    row.value = value
    session.add(row)
    session.commit()


def now(session: Session) -> datetime:
    """Demo clock: real UTC time plus a fast-forward offset (days) set from the demo panel."""
    offset = float(kv_get(session, "clock_offset_days", "0") or 0)
    return models.utcnow() + timedelta(days=offset)


def audit(session: Session, actor: str, action: str, ref: str = "", **detail) -> None:
    """Every state change writes an AuditEvent (section 11)."""
    clean = {k: (str(v) if not isinstance(v, (int, float, bool, str, type(None), list, dict)) else v)
             for k, v in detail.items()}
    session.add(models.AuditEvent(at=now(session), actor=actor, action=action, ref=ref, detail=clean))


__all__ = ["engine", "init_db", "reset_db", "get_session", "kv_get", "kv_set", "now", "audit", "select"]
