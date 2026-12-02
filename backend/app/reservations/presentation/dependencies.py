from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.reservations.application.create_reservation import CreateReservation
from app.reservations.application.list_available_seats import ListAvailableSeats
from app.reservations.infrastructure.repository import SQLAlchemyReservationRepository


def get_reservation_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SQLAlchemyReservationRepository:
    return SQLAlchemyReservationRepository(db)


def get_list_available_seats(
    repository: Annotated[
        SQLAlchemyReservationRepository, Depends(get_reservation_repository)
    ],
) -> ListAvailableSeats:
    return ListAvailableSeats(repository)


def get_create_reservation(
    repository: Annotated[
        SQLAlchemyReservationRepository, Depends(get_reservation_repository)
    ],
) -> CreateReservation:
    return CreateReservation(repository)
