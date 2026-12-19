"""Initial schema for SB TELECOME models.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-20
"""
from alembic import op
import app.models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    # This bootstrap revision is intended for a brand-new database only.
    # Later revisions must use explicit operations, not metadata.create_all.
    from app.database import Base
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    # Drop only tables owned by this revision in reverse FK dependency order.
    # Avoid metadata.drop_all(), which could remove unrelated future tables.
    op.drop_table("business_memberships")
    op.drop_table("hotspot_vouchers")
    op.drop_table("hotspot_plans")
    op.drop_table("router_models")
    op.drop_table("refresh_sessions")
    op.drop_table("businesses")
    op.drop_table("users")
