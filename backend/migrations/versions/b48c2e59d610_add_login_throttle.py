"""Add shared login attempt counters.

Revision ID: b48c2e59d610
Revises: a63b91df25e0
"""

import sqlalchemy as sa
from alembic import op

revision = "b48c2e59d610"
down_revision = "a63b91df25e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("key", sa.String(66), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_login_attempts_expires_at", "login_attempts", ["expires_at"])


def downgrade() -> None:
    op.drop_table("login_attempts")
