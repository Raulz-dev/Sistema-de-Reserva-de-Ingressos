"""Add session seat dimensions and temporary reservations.

Revision ID: a63b91df25e0
Revises: f4a1c8e7b2d9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a63b91df25e0"
down_revision: str | Sequence[str] | None = "f4a1c8e7b2d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("seat_row_count", sa.Integer(), nullable=True))
    op.add_column("sessions", sa.Column("seat_seats_per_row", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE sessions
        SET seat_row_count = rooms.row_count, seat_seats_per_row = rooms.seats_per_row
        FROM rooms
        WHERE sessions.room_id = rooms.id
        """
    )
    op.alter_column("sessions", "seat_row_count", nullable=False)
    op.alter_column("sessions", "seat_seats_per_row", nullable=False)
    op.create_check_constraint(
        "ck_sessions_positive_seat_dimensions",
        "sessions",
        "seat_row_count > 0 AND seat_seats_per_row > 0",
    )

    op.create_table(
        "reservations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["usuarios.id"]),
        sa.UniqueConstraint("session_id", "id", name="uq_reservations_session_id_id"),
        sa.CheckConstraint("expires_at > created_at", name="ck_reservations_valid_period"),
    )
    op.create_table(
        "seat_holds",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("seat_number", sa.Integer(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("session_id", "row_number", "seat_number"),
        sa.ForeignKeyConstraint(
            ["session_id", "reservation_id"],
            ["reservations.session_id", "reservations.id"],
            name="fk_seat_holds_reservation_in_session",
        ),
        sa.CheckConstraint(
            "row_number > 0 AND seat_number > 0", name="ck_seat_holds_positive_coordinates"
        ),
    )


def downgrade() -> None:
    op.drop_table("seat_holds")
    op.drop_table("reservations")
    op.drop_constraint("ck_sessions_positive_seat_dimensions", "sessions", type_="check")
    op.drop_column("sessions", "seat_seats_per_row")
    op.drop_column("sessions", "seat_row_count")
