"""Import every model module so Base.metadata is complete (Alembic).

Schemas with tables: `audit`, `records` (Phase 1), `corpus` (Phase 2).
`memory`, `eval` and `iam` get tables in later phases.
"""

from app.db.models import audit, corpus, records  # noqa: F401

__all__ = ["audit", "corpus", "records"]
