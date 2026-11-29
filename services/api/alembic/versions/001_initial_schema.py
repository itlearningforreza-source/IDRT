"""initial_schema

Revision ID: 001
Revises:
Create Date: 2026-11-29

Baseline migration generated from SQLAlchemy metadata (single source of truth:
services/api/database.py). Guarantees the DB schema matches the ORM models.
"""
from typing import Sequence, Union

from alembic import op

from database import Base  # noqa: F401  (models registered on Base.metadata)

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
