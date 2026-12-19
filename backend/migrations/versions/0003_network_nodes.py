"""Create tenant-scoped network node inventory and credentials.

Revision ID: 0003_network_nodes
Revises: 0002_payment_intents
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_network_nodes"
down_revision = "0002_payment_intents"
branch_labels = None
depends_on = None


def upgrade():
    if "network_nodes" not in inspect(op.get_bind()).get_table_names():
        op.create_table(
            "network_nodes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
            sa.Column("node_name", sa.String(length=120), nullable=False),
            sa.Column("vendor", sa.String(length=40), nullable=False),
            sa.Column("model", sa.String(length=120), nullable=True),
            sa.Column("hardware_revision", sa.String(length=80), nullable=True),
            sa.Column("firmware_version", sa.String(length=120), nullable=True),
            sa.Column("management_protocol", sa.String(length=32), nullable=False),
            sa.Column("enrollment_token_hash", sa.String(length=64), nullable=True),
            sa.Column("enrollment_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("node_token_hash", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("telemetry_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("enrollment_token_hash", name="uq_network_nodes_enrollment_token_hash"),
            sa.UniqueConstraint("node_token_hash", name="uq_network_nodes_node_token_hash"),
        )
        op.create_index("ix_network_nodes_id", "network_nodes", ["id"])
        op.create_index("ix_network_nodes_business_id", "network_nodes", ["business_id"])
        op.create_index("ix_network_nodes_status", "network_nodes", ["status"])


def downgrade():
    if "network_nodes" in inspect(op.get_bind()).get_table_names():
        op.drop_table("network_nodes")
