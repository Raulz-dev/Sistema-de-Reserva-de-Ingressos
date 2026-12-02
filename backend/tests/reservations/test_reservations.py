from datetime import UTC, datetime
from uuid import UUID, uuid7
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.reservations.domain.reservation import AvailableSeatPage, Reservation, Seat
from app.reservations.presentation.dependencies import get_reservation_repository
from app.users.domain.user import User
from app.users.presentation.dependencies import get_current_user

NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


class FakeReservationRepository:
    def __init__(self) -> None:
        self.reservations: list[Reservation] = []

    async def list_available_seats(
        self, session_id: UUID, offset: int, limit: int
    ) -> AvailableSeatPage:
        return AvailableSeatPage([Seat(1, 1), Seat(2, 1), Seat(2, 2)], None)

    async def create_reservation(
        self, session_id: UUID, user_id: UUID, seats: tuple[Seat, ...]
    ) -> Reservation:
        reservation = Reservation(session_id, user_id, seats, NOW)
        self.reservations.append(reservation)
        return reservation


@pytest.fixture
def repository(monkeypatch: pytest.MonkeyPatch) -> FakeReservationRepository:
    fake = FakeReservationRepository()
    monkeypatch.setitem(
        app.dependency_overrides, get_reservation_repository, lambda: fake
    )
    return fake


@pytest.fixture
def user(monkeypatch: pytest.MonkeyPatch) -> User:
    authenticated = User("Pessoa Teste", "pessoa@example.com", "hash")
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user, lambda: authenticated
    )
    return authenticated


async def test_seats_are_public_and_identified_by_coordinates(repository) -> None:
    session_id = uuid7()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/sessions/{session_id}/seats")

    assert response.status_code == 200
    assert response.json() == {
        "session_id": str(session_id),
        "available_seats": ["1-1", "2-1", "2-2"],
        "next_offset": None,
    }


async def test_creation_requires_authentication(repository) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/sessions/{uuid7()}/reservations", json={"seat_ids": ["1-1"]}
        )

    assert response.status_code == 401
    assert not repository.reservations


@pytest.mark.parametrize(
    "seat_ids", ([], ["1-1", "1-1"], ["01-1"], ["1-0"], ["1-1\n"], ["1-２"])
)
async def test_creation_rejects_invalid_selection(repository, user, seat_ids) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/sessions/{uuid7()}/reservations", json={"seat_ids": seat_ids}
        )

    assert response.status_code == 422
    assert not repository.reservations


async def test_creation_binds_authenticated_owner_and_server_expiration(
    repository, user
) -> None:
    session_id = uuid7()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/v1/sessions/{session_id}/reservations",
            json={"seat_ids": ["2-1", "1-2"]},
        )

    assert response.status_code == 201
    (reservation,) = repository.reservations
    assert reservation.user_id == user.id
    assert response.json() == {
        "id": str(reservation.id),
        "session_id": str(session_id),
        "seat_ids": ["2-1", "1-2"],
        "expires_at": "2026-12-02T12:10:00Z",
    }


def test_reservation_duration_is_ten_minutes_across_timezone_transition() -> None:
    created_at = datetime(2026, 11, 1, 1, 55, tzinfo=ZoneInfo("America/New_York"))
    reservation = Reservation(uuid7(), uuid7(), (Seat(1, 1),), created_at)

    assert reservation.expires_at == datetime(2026, 11, 1, 6, 5, tzinfo=UTC)
