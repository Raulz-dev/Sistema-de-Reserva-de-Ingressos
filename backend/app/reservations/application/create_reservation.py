from uuid import UUID

from app.reservations.domain.exceptions import InvalidSeatsError
from app.reservations.domain.limits import MAX_SEATS_PER_ACCOUNT_PER_SESSION
from app.reservations.domain.repository import ReservationRepository
from app.reservations.domain.reservation import Reservation, Seat


class CreateReservation:
    def __init__(self, repository: ReservationRepository) -> None:
        self._repository = repository

    async def execute(
        self, session_id: UUID, user_id: UUID, seat_ids: list[str]
    ) -> Reservation:
        if not seat_ids:
            raise InvalidSeatsError("Informe pelo menos um assento.")
        if len(seat_ids) > MAX_SEATS_PER_ACCOUNT_PER_SESSION:
            raise InvalidSeatsError(
                f"Selecione até {MAX_SEATS_PER_ACCOUNT_PER_SESSION} assentos por pedido."
            )
        seats = tuple(Seat.from_id(seat_id) for seat_id in seat_ids)
        if len(set(seats)) != len(seats):
            raise InvalidSeatsError("A lista contém assentos repetidos.")
        return await self._repository.create_reservation(session_id, user_id, seats)
