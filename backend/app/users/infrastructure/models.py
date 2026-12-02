from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Index, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin, TimestampMixin
from app.users.domain.enums import UserRole


class UserModel(Base, IdMixin, TimestampMixin):
    __tablename__ = "usuarios"

    name: Mapped[str] = mapped_column(nullable=False)
    email: Mapped[str] = mapped_column(nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(nullable=False)
    recovery_disabled: Mapped[bool] = mapped_column(
        server_default=true(), nullable=False
    )
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            name="user_role",
            values_callable=lambda roles: [role.value for role in roles],
        ),
        default=UserRole.USER,
        nullable=False,
    )

    def __str__(self) -> str:
        return self.name


class EmailTokenModel(Base):
    __tablename__ = "user_email_tokens"
    __table_args__ = (
        Index("ix_user_email_tokens_subject", "user_id"),
        Index("ix_user_email_tokens_expires", "expires_at"),
        Index("ix_user_email_tokens_cooldown", "email", "purpose", "expires_at"),
        CheckConstraint(
            "(purpose = 'registration' AND user_id IS NULL) OR "
            "(purpose IN ('password_reset', 'email_verification') AND user_id IS NOT NULL)",
            name="ck_user_email_tokens_subject",
        ),
    )

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
