"""Add hashed account email tokens and recovery status.

Revision ID: f58be7cc2a19
Revises: b48c2e59d610
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f58be7cc2a19"
down_revision: str | Sequence[str] | None = "b48c2e59d610"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "usuarios",
        sa.Column(
            "recovery_disabled", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
    )
    op.create_table(
        "user_email_tokens",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("usuarios.id", ondelete="CASCADE")
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(purpose = 'registration' AND user_id IS NULL) OR "
            "(purpose IN ('password_reset', 'email_verification') AND user_id IS NOT NULL)",
            name="ck_user_email_tokens_subject",
        ),
    )
    op.create_index("ix_user_email_tokens_subject", "user_email_tokens", ["user_id"])
    op.create_index("ix_user_email_tokens_expires", "user_email_tokens", ["expires_at"])
    op.create_index(
        "ix_user_email_tokens_cooldown",
        "user_email_tokens",
        ["email", "purpose", "expires_at"],
    )


def downgrade() -> None:
    op.drop_table("user_email_tokens")
    op.drop_column("usuarios", "recovery_disabled")
