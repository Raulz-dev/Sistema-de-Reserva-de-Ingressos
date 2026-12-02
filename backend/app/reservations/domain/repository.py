from typing import Protocol
from uuid import UUID

from app.reservations.domain.reservation import Reservation, Seat


class ReservationRepository(Protocol):
    async def list_available_seats(self, session_id: UUID) -> list[Seat]: ...

    async def create_reservation(
        self, session_id: UUID, user_id: UUID, seats: tuple[Seat, ...]
    ) -> Reservation: ...
