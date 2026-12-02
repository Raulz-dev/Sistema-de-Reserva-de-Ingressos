from typing import Protocol
from uuid import UUID

from app.reservations.domain.reservation import AvailableSeatPage, Reservation, Seat


class ReservationRepository(Protocol):
    async def list_available_seats(
        self, session_id: UUID, offset: int, limit: int
    ) -> AvailableSeatPage: ...

    async def create_reservation(
        self, session_id: UUID, user_id: UUID, seats: tuple[Seat, ...]
    ) -> Reservation: ...
