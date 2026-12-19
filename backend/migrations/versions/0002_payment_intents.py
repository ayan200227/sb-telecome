"""Add payment intent ledger for hosted checkout and provider callback tracking.

Revision ID: 0002_payment_intents
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_payment_intents"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    # 0001 is a metadata-based bootstrap; on fresh DBs it may already have
    # created this table. Keep this revision safe for both fresh and upgraded DBs.
    if "payment_intents" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "payment_intents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("invoice_ref", sa.String(length=40), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("amount_paisa", sa.Integer(), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False, server_default="BDT"),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
            sa.Column("transaction_id", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("invoice_ref", name="uq_payment_intents_invoice_ref"),
            sa.UniqueConstraint("transaction_id", name="uq_payment_intents_transaction_id"),
        )
        op.create_index("ix_payment_intents_id", "payment_intents", ["id"])
        op.create_index("ix_payment_intents_invoice_ref", "payment_intents", ["invoice_ref"])
        op.create_index("ix_payment_intents_provider", "payment_intents", ["provider"])
        op.create_index("ix_payment_intents_status", "payment_intents", ["status"])


def downgrade():
    if "payment_intents" in inspect(op.get_bind()).get_table_names():
        op.drop_table("payment_intents")
