"""Account lockout, encrypted TOTP seeds, MFA recovery codes, and password-reset tokens.

Idempotent: each step checks the live schema first, so it is safe on fresh and existing databases.

Revision ID: 0002_mfa_lockout_reset
Revises: 0001_baseline
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_mfa_lockout_reset"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"
    existing = _columns("users")
    if "failed_login_count" not in existing:
        op.add_column("users", sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"))
    if "locked_until" not in existing:
        op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    if "mfa_secret" not in existing:
        op.add_column("users", sa.Column("mfa_secret", sa.String(255), nullable=True))
    elif is_postgres:
        # Encrypted seeds are longer than the 64-character plaintext seeds the earlier build stored.
        op.alter_column("users", "mfa_secret", existing_type=sa.String(64), type_=sa.String(255))
    if "mfa_enabled" not in existing:
        op.add_column("users", sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false() if is_postgres else sa.text("0")))
    if "mfa_last_counter" not in existing:
        op.add_column("users", sa.Column("mfa_last_counter", sa.BigInteger(), nullable=True))
    if "mfa_recovery_hashes" not in existing:
        op.add_column("users", sa.Column("mfa_recovery_hashes", sa.Text(), nullable=True))

    if "password_reset_tokens" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])
        op.create_index("ix_password_reset_tokens_token_hash", "password_reset_tokens", ["token_hash"])


def downgrade() -> None:
    op.drop_table("password_reset_tokens")
    for column in ("mfa_recovery_hashes", "mfa_last_counter", "mfa_enabled", "mfa_secret", "locked_until", "failed_login_count"):
        op.drop_column("users", column)
