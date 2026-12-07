"""Engine + session factory (ARCH-004, ARCH-015).

`session_scope(patient_scope=...)` sets the `app.current_patient_scope` GUC
read by the row-level security policies on `records.*`. The engine is
created lazily so importing this module never needs a database.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


@contextmanager
def session_scope(patient_scope: str | None = None) -> Iterator[Session]:
    session = _session_factory()()
    try:
        if patient_scope is not None:
            session.execute(
                text("SELECT set_config('app.current_patient_scope', :s, true)"),
                {"s": patient_scope},
            )
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
