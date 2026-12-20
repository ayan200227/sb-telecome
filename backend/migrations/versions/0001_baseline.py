"""Baseline schema as of v0.6.0.

Fresh databases get every table from the current models. Databases that already exist are left alone,
and 0002 brings them up to date.

Revision ID: 0001_baseline
Revises:
"""

import sqlalchemy as sa
from alembic import op

from app.database import Base

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "users" not in inspector.get_table_names():
        Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    raise NotImplementedError("The baseline is not reversible; restore from a backup instead.")
