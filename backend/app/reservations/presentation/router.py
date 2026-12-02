from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.reservations.application.create_reservation import CreateReservation
from app.reservations.application.list_available_seats import ListAvailableSeats
from app.reservations.domain.exceptions import (
    InvalidSeatsError,
    ReservationError,
    ReservationSessionNotFoundError,
    ReservationSessionUnavailableError,
)
from app.reservations.domain.reservation import MAX_SEAT_OFFSET, MAX_SEAT_PAGE_SIZE
from app.reservations.presentation.dependencies import (
    get_create_reservation,
    get_list_available_seats,
)
from app.reservations.presentation.schemas import (
    AvailableSeatsResponse,
    CreateReservationRequest,
    ReservationResponse,
)
from app.users.domain.user import User
from app.users.presentation.dependencies import get_current_user

router = APIRouter(prefix="/sessions/{session_id}", tags=["Reservations"])


def raise_reservation_http_error(error: ReservationError) -> NoReturn:
    if isinstance(error, ReservationSessionNotFoundError):
        status_code = status.HTTP_404_NOT_FOUND
    elif isinstance(error, InvalidSeatsError):
        status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    else:
        status_code = status.HTTP_409_CONFLICT
    raise HTTPException(status_code=status_code, detail=str(error)) from error


@router.get("/seats", response_model=AvailableSeatsResponse)
async def list_available_seats(
    session_id: UUID,
    use_case: Annotated[ListAvailableSeats, Depends(get_list_available_seats)],
    offset: Annotated[int, Query(ge=0, le=MAX_SEAT_OFFSET)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_SEAT_PAGE_SIZE)] = MAX_SEAT_PAGE_SIZE,
) -> AvailableSeatsResponse:
    try:
        page = await use_case.execute(session_id, offset, limit)
    except (
        ReservationSessionNotFoundError,
        ReservationSessionUnavailableError,
    ) as error:
        raise_reservation_http_error(error)
    return AvailableSeatsResponse(
        session_id=session_id,
        available_seats=[seat.id for seat in page.seats],
        next_offset=str(page.next_offset) if page.next_offset is not None else None,
    )


@router.post(
    "/reservations",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_reservation(
    session_id: UUID,
    data: CreateReservationRequest,
    user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[CreateReservation, Depends(get_create_reservation)],
) -> ReservationResponse:
    try:
        reservation = await use_case.execute(session_id, user.id, data.seat_ids)
    except ReservationError as error:
        raise_reservation_http_error(error)
    return ReservationResponse(
        id=reservation.id,
        session_id=reservation.session_id,
        seat_ids=[seat.id for seat in reservation.seats],
        expires_at=reservation.expires_at,
    )
