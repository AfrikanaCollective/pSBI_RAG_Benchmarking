"""Alembic environment (ARCH-004).

Connects with `ALEMBIC_DATABASE_URL` (DDL-capable), never the restricted
runtime role. Schemas and roles are created by deploy/postgres/init before
migrations run. Ported from Hospital_RAG_Platform `alembic/env.py`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import engine_from_config, pool

import app.db.models  # noqa: F401  -- registers every table on Base.metadata
from alembic import context
from app.config import get_settings
from app.db.base import Base

config = context.config
config.set_main_option("sqlalchemy.url", get_settings().alembic_database_url)
target_metadata = Base.metadata

_MANAGED_SCHEMAS = {"corpus", "records", "memory", "eval", "audit", "iam"}
# LangGraph's checkpointer manages its own tables (Phase 5).
_UNMANAGED_TABLES = {"memory.langgraph_checkpoint"}


def _include_object(obj: Any, name: str, type_: str, reflected: bool, compare_to: Any) -> bool:  # noqa: ARG001
    schema = getattr(obj, "schema", None)
    if type_ == "table" and f"{schema}.{name}" in _UNMANAGED_TABLES:
        return False
    if type_ in {"table", "column"} and schema is not None:
        return schema in _MANAGED_SCHEMAS
    return True


def _configure(**kwargs: Any) -> None:
    context.configure(
        target_metadata=target_metadata,
        include_schemas=True,
        include_object=_include_object,
        compare_type=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    _configure(url=config.get_main_option("sqlalchemy.url"))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
