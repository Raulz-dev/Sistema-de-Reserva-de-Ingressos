
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin


class ReservationModel(Base, IdMixin):
    __tablename__ = "reservations"
    __table_args__ = (
        UniqueConstraint("session_id", "id", name="uq_reservations_session_id_id"),
        CheckConstraint("expires_at > created_at", name="ck_reservations_valid_period"),
    )

    session_id: Mapped[UUID] = mapped_column(ForeignKey("sessions.id"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("usuarios.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SeatHoldModel(Base):
    __tablename__ = "seat_holds"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "reservation_id"],
            ["reservations.session_id", "reservations.id"],
            name="fk_seat_holds_reservation_in_session",
        ),
        CheckConstraint(
            "row_number > 0 AND seat_number > 0", name="ck_seat_holds_positive_coordinates"
        ),
    )

    session_id: Mapped[UUID] = mapped_column(primary_key=True)
    row_number: Mapped[int] = mapped_column(primary_key=True)
    seat_number: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[UUID] = mapped_column(nullable=False)
