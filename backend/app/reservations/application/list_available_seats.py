from uuid import UUID

from app.reservations.domain.repository import ReservationRepository
from app.reservations.domain.reservation import Seat


class ListAvailableSeats:
    def __init__(self, repository: ReservationRepository) -> None:
        self._repository = repository

    async def execute(self, session_id: UUID) -> list[Seat]:
        return await self._repository.list_available_seats(session_id)
