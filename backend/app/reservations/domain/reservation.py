import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

from app.reservations.domain.exceptions import (
    InvalidSeatsError,
    ReservationSessionUnavailableError,
)

SEAT_ID_PATTERN = re.compile(r"[1-9][0-9]{0,9}-[1-9][0-9]{0,9}")
HOLD_DURATION = timedelta(minutes=10)


@dataclass(frozen=True)
class Seat:
    row: int
    number: int

    @property
    def id(self) -> str:
        return f"{self.row}-{self.number}"

    @classmethod
    def from_id(cls, seat_id: str) -> Seat:
        if not SEAT_ID_PATTERN.fullmatch(seat_id):
            raise InvalidSeatsError("Informe os assentos no formato fileira-posição.")
        row, number = seat_id.split("-")
        return cls(int(row), int(number))


@dataclass(frozen=True)
class ReservationSession:
    id: UUID
    starts_at: datetime
    is_active: bool
    row_count: int
    seats_per_row: int

    def ensure_eligible(self, now: datetime) -> None:
        if not self.is_active or self.starts_at.astimezone(UTC) <= now.astimezone(UTC):
            raise ReservationSessionUnavailableError(
                "Sessão indisponível para reservas."
            )

    def validate_seats(self, seats: tuple[Seat, ...]) -> None:
        if any(
            not (
                1 <= seat.row <= self.row_count
                and 1 <= seat.number <= self.seats_per_row
            )
            for seat in seats
        ):
            raise InvalidSeatsError("Um ou mais assentos não existem nesta sessão.")

    def available_seats(self, occupied: set[Seat]) -> list[Seat]:
        return [
            seat
            for row in range(1, self.row_count + 1)
            for number in range(1, self.seats_per_row + 1)
            if (seat := Seat(row, number)) not in occupied
        ]


@dataclass(frozen=True)
class Reservation:
    session_id: UUID
    user_id: UUID
    seats: tuple[Seat, ...]
    created_at: datetime
    id: UUID = field(default_factory=uuid7)

    @property
    def expires_at(self) -> datetime:
        return self.created_at.astimezone(UTC) + HOLD_DURATION
