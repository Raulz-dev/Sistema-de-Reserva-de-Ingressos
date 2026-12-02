from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.reservations.domain.limits import MAX_SEATS_PER_ACCOUNT_PER_SESSION


class AvailableSeatsResponse(BaseModel):
    session_id: UUID
    available_seats: list[str]
    next_offset: str | None


class CreateReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seat_ids: list[str] = Field(
        min_length=1,
        max_length=MAX_SEATS_PER_ACCOUNT_PER_SESSION,
        description="Identificadores no formato fileira-posição.",
    )


class ReservationResponse(BaseModel):
    id: UUID
    session_id: UUID
    seat_ids: list[str]
    expires_at: datetime
