import asyncio
import os
from collections.abc import AsyncIterator, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import Select, func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.cinemas.infrastructure.models import CinemaModel, RoomModel
from app.database.models import Base
from app.database.session import get_db
from app.main import app
from app.movies.infrastructure.model import MovieModel
from app.reservations.infrastructure.models import ReservationModel, SeatHoldModel
from app.security.jwt import JWTService
from app.sessions.infrastructure.model import SessionModel
from app.users.domain.enums import UserRole
from app.users.infrastructure.models import UserModel
from app.users.presentation.dependencies import get_jwt_service

API = "/api/v1"


@dataclass
class CinemaTest:
    http: AsyncClient
    db: async_sessionmaker[AsyncSession]
    jwt: JWTService
    cinema_id: UUID
    room_id: UUID
    movie_id: UUID
    admin_id: UUID
    users: tuple[UUID, UUID]
    contender_pids: list[int] | None = None

    def auth(self, user_id: UUID) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.jwt.create_token(user_id)}"}

    async def create_session(self, starts_in: timedelta = timedelta(hours=2)) -> UUID:
        starts_at = datetime.now(UTC) + starts_in
        response = await self.http.post(
            f"{API}/sessions",
            headers=self.auth(self.admin_id),
            json={
                "movie_id": str(self.movie_id),
                "room_id": str(self.room_id),
                "starts_at": starts_at.isoformat(),
                "ends_at": (starts_at + timedelta(hours=1)).isoformat(),
                "price": "25.00",
            },
        )
        assert response.status_code == 201, response.text
        return UUID(response.json()["id"])

    async def available(self, session_id: UUID) -> list[str]:
        response = await self.http.get(f"{API}/sessions/{session_id}/seats")
        assert response.status_code == 200, response.text
        assert response.json()["session_id"] == str(session_id)
        return response.json()["available_seats"]

    async def reserve(
        self, session_id: UUID, user_id: UUID, seats: list[str]
    ) -> Response:
        return await self.http.post(
            f"{API}/sessions/{session_id}/reservations",
            headers=self.auth(user_id),
            json={"seat_ids": seats},
        )

    async def persisted(
        self, session_id: UUID
    ) -> tuple[list[ReservationModel], dict[tuple[int, int], UUID]]:
        async with self.db() as db:
            reservations = list(
                await db.scalars(
                    select(ReservationModel).where(
                        ReservationModel.session_id == session_id
                    )
                )
            )
            holds = await db.scalars(
                select(SeatHoldModel).where(SeatHoldModel.session_id == session_id)
            )
            return reservations, {
                (hold.row_number, hold.seat_number): hold.reservation_id
                for hold in holds
            }


@pytest.fixture
async def cinema() -> AsyncIterator[CinemaTest]:
    database_url = os.environ.get("TEST_RESERVATIONS_DATABASE_URL")
    if not database_url:
        pytest.skip("Defina TEST_RESERVATIONS_DATABASE_URL com um PostgreSQL isolado.")

    url = make_url(database_url)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.database
        or not url.database.endswith("_test")
    ):
        pytest.fail("Use postgresql+psycopg e um banco isolado com sufixo _test.")

    schema = f"reservations_{uuid7().hex}"
    admin_engine = create_async_engine(url)
    test_engine = create_async_engine(
        url, connect_args={"options": f"-csearch_path={schema}"}
    )
    db_factory = async_sessionmaker(test_engine, expire_on_commit=False)
    jwt = JWTService("cinema-reservations-test-secret-0000", 5, "HS256")

    try:
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with db_factory.begin() as db:
            theater = CinemaModel(
                name="Cinema Teste",
                street="Rua Teste",
                number="1",
                neighborhood="Bairro Teste",
                zip_code="60000000",
            )
            movie = MovieModel(
                title="Filme Teste",
                synopsis="Sinopse de teste",
                age_rating="L",
                duration_minutes=60,
                genre="Drama",
            )
            admin = UserModel(
                name="Pessoa Administradora",
                email="admin@example.com",
                password_hash="hash-de-teste",
                role=UserRole.ADMIN,
            )
            users = tuple(
                UserModel(
                    name=f"Pessoa {name}",
                    email=f"{name.lower()}@example.com",
                    password_hash="hash-de-teste",
                )
                for name in ("Alfa", "Beta")
            )
            db.add_all([theater, movie, admin, *users])
            await db.flush()
            room = RoomModel(
                cinema_id=theater.id, name="Sala Teste", row_count=2, seats_per_row=3
            )
            db.add(room)
            await db.flush()

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as http:
            test = CinemaTest(
                http,
                db_factory,
                jwt,
                theater.id,
                room.id,
                movie.id,
                admin.id,
                (users[0].id, users[1].id),
            )

            async def get_test_db() -> AsyncIterator[AsyncSession]:
                async with db_factory() as db:
                    if test.contender_pids is not None:
                        pid = await db.scalar(select(func.pg_backend_pid()))
                        test.contender_pids.append(pid)
                    yield db

            app.dependency_overrides[get_db] = get_test_db
            app.dependency_overrides[get_jwt_service] = lambda: jwt
            try:
                yield test
            finally:
                app.dependency_overrides.pop(get_db, None)
                app.dependency_overrides.pop(get_jwt_service, None)
    finally:
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await admin_engine.dispose()


async def simultaneous_reservations(
    cinema: CinemaTest, session_id: UUID, batches: list[tuple[UUID, list[str]]]
) -> list[Response]:
    return await contend_for_row_lock(
        cinema,
        select(SessionModel.id).where(SessionModel.id == session_id),
        [cinema.reserve(session_id, user_id, seats) for user_id, seats in batches],
    )


async def contend_for_row_lock(
    cinema: CinemaTest,
    row: Select[tuple[UUID]],
    requests: list[Coroutine[None, None, Response]],
) -> list[Response]:
    cinema.contender_pids = []
    try:
        # A trava externa sai somente após as duas transações entrarem na disputa.
        async with asyncio.TaskGroup() as contenders, cinema.db.begin() as blocker:
            await blocker.scalar(row.with_for_update())
            requests_in_flight = [
                contenders.create_task(request) for request in requests
            ]
            async with asyncio.timeout(5):
                while True:
                    if len(cinema.contender_pids) == 2:
                        await blocker.execute(select(func.pg_stat_clear_snapshot()))
                        waiting = await blocker.scalar(
                            text(
                                "SELECT count(*) FROM pg_stat_activity "
                                "WHERE pid = ANY(:pids) AND wait_event_type = 'Lock'"
                            ),
                            {"pids": cinema.contender_pids},
                        )
                        if waiting == 2:
                            break
                    await asyncio.sleep(0.01)
        return [request.result() for request in requests_in_flight]
    finally:
        cinema.contender_pids = None


async def test_simultaneous_reservations_persist_one_winner(cinema: CinemaTest) -> None:
    session_id = await cinema.create_session()
    responses = await simultaneous_reservations(
        cinema, session_id, [(user_id, ["1-1"]) for user_id in cinema.users]
    )

    assert sorted(response.status_code for response in responses) == [201, 409]
    winner = next(
        index for index, response in enumerate(responses) if response.status_code == 201
    )

    reservations, holds = await cinema.persisted(session_id)
    assert len(reservations) == 1
    reservation = reservations[0]
    assert reservation.id == UUID(responses[winner].json()["id"])
    assert reservation.user_id == cinema.users[winner]
    assert holds == {(1, 1): reservation.id}
    assert "1-1" not in await cinema.available(session_id)


async def test_concurrent_batches_for_same_account_respect_quota(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    user_id = cinema.users[0]
    first = await cinema.reserve(session_id, user_id, ["1-1"])
    assert first.status_code == 201, first.text
    batches = [(user_id, ["1-2", "1-3"]), (user_id, ["2-1", "2-2", "2-3"])]

    # Both batches fit with the existing hold, but the combined total would be six.
    responses = await simultaneous_reservations(cinema, session_id, batches)

    assert sorted(response.status_code for response in responses) == [201, 409]
    winner = next(response for response in responses if response.status_code == 201)
    reservations, holds = await cinema.persisted(session_id)
    assert {str(reservation.id) for reservation in reservations} == {
        first.json()["id"],
        winner.json()["id"],
    }
    assert all(reservation.user_id == user_id for reservation in reservations)
    assert len(holds) <= 5
    assert {f"{row}-{number}" for row, number in holds} == {
        "1-1",
        *winner.json()["seat_ids"],
    }


async def test_quota_sums_active_batches_and_expiration_releases_it(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    user_id = cinema.users[0]
    first_batch = ["1-1", "1-2", "1-3"]
    oversized = await cinema.reserve(
        session_id, user_id, [*first_batch, "2-1", "2-2", "2-3"]
    )
    assert oversized.status_code == 422, oversized.text
    assert await cinema.persisted(session_id) == ([], {})

    first = await cinema.reserve(session_id, user_id, first_batch)
    second = await cinema.reserve(session_id, user_id, ["2-1", "2-2"])
    assert first.status_code == second.status_code == 201
    denied = await cinema.reserve(session_id, user_id, ["2-3"])
    assert denied.status_code == 409, denied.text
    reservations, holds = await cinema.persisted(session_id)
    assert {str(reservation.id) for reservation in reservations} == {
        first.json()["id"],
        second.json()["id"],
    }
    assert set(holds) == {(1, 1), (1, 2), (1, 3), (2, 1), (2, 2)}

    async with cinema.db.begin() as db:
        expired_at = await db.scalar(select(func.clock_timestamp())) - timedelta(
            seconds=1
        )
        await db.execute(
            update(ReservationModel)
            .where(ReservationModel.id == UUID(first.json()["id"]))
            .values(
                created_at=expired_at - timedelta(minutes=10),
                expires_at=expired_at,
            )
        )

    replacement = await cinema.reserve(session_id, user_id, first_batch)
    assert replacement.status_code == 201, replacement.text
    other_account = await cinema.reserve(session_id, cinema.users[1], ["2-3"])
    assert other_account.status_code == 201, other_account.text
    _, holds = await cinema.persisted(session_id)
    assert {str(owner) for owner in holds.values()} == {
        replacement.json()["id"],
        second.json()["id"],
        other_account.json()["id"],
    }
    assert (
        sum(str(owner) != other_account.json()["id"] for owner in holds.values()) == 5
    )


async def test_conflicting_batch_persists_no_partial_reservation(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    first = await cinema.reserve(session_id, cinema.users[0], ["1-2"])
    assert first.status_code == 201, first.text

    conflict = await cinema.reserve(session_id, cinema.users[1], ["1-1", "1-2", "1-3"])
    assert conflict.status_code == 409, conflict.text
    assert await cinema.available(session_id) == ["1-1", "1-3", "2-1", "2-2", "2-3"]

    reservations, holds = await cinema.persisted(session_id)
    existing_id = UUID(first.json()["id"])
    assert [reservation.id for reservation in reservations] == [existing_id]
    assert holds == {(1, 2): existing_id}


async def test_expired_hold_is_available_and_can_be_replaced(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    first = await cinema.reserve(session_id, cinema.users[0], ["2-1"])
    assert first.status_code == 201, first.text
    assert "2-1" not in await cinema.available(session_id)

    first_id = UUID(first.json()["id"])
    async with cinema.db.begin() as db:
        reservation = await db.get(ReservationModel, first_id)
        assert reservation.expires_at - reservation.created_at == timedelta(minutes=10)
        assert reservation.expires_at == datetime.fromisoformat(
            first.json()["expires_at"]
        )
        expired_at = await db.scalar(select(func.clock_timestamp())) - timedelta(
            seconds=1
        )
        await db.execute(
            update(ReservationModel)
            .where(ReservationModel.id == first_id)
            .values(
                created_at=expired_at - timedelta(minutes=10),
                expires_at=expired_at,
            )
        )

    assert "2-1" in await cinema.available(session_id)
    reservations, holds = await cinema.persisted(session_id)
    assert [reservation.id for reservation in reservations] == [first_id]
    assert holds == {(2, 1): first_id}

    second = await cinema.reserve(session_id, cinema.users[1], ["2-1"])
    assert second.status_code == 201, second.text
    second_id = UUID(second.json()["id"])
    assert second_id != first_id
    assert "2-1" not in await cinema.available(session_id)

    reservations, holds = await cinema.persisted(session_id)
    by_id = {reservation.id: reservation for reservation in reservations}
    assert {key: item.user_id for key, item in by_id.items()} == {
        first_id: cinema.users[0],
        second_id: cinema.users[1],
    }
    assert by_id[first_id].expires_at == expired_at
    assert by_id[second_id].expires_at - by_id[second_id].created_at == timedelta(
        minutes=10
    )
    assert holds == {(2, 1): second_id}


async def test_existing_session_keeps_seats_after_room_resize(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    original_seats = ["1-1", "1-2", "1-3", "2-1", "2-2", "2-3"]
    assert await cinema.available(session_id) == original_seats
    first = await cinema.reserve(session_id, cinema.users[0], ["2-3"])
    assert first.status_code == 201, first.text

    resize = await cinema.http.put(
        f"{API}/cinemas/{cinema.cinema_id}/rooms/{cinema.room_id}",
        headers=cinema.auth(cinema.admin_id),
        json={"row_count": 1, "seats_per_row": 2},
    )
    assert resize.status_code == 200, resize.text
    assert await cinema.available(session_id) == original_seats[:-1]

    next_session = await cinema.create_session(starts_in=timedelta(hours=4))
    assert await cinema.available(next_session) == ["1-1", "1-2"]

    reservations, holds = await cinema.persisted(session_id)
    existing_id = UUID(first.json()["id"])
    assert [reservation.id for reservation in reservations] == [existing_id]
    assert holds == {(2, 3): existing_id}
    assert await cinema.persisted(next_session) == ([], {})
    async with cinema.db() as db:
        original = await db.get(SessionModel, session_id)
        new = await db.get(SessionModel, next_session)
        assert (original.seat_row_count, original.seat_seats_per_row) == (2, 3)
        assert (new.seat_row_count, new.seat_seats_per_row) == (1, 2)


async def test_session_changes_room_only_when_snapshot_fits(cinema: CinemaTest) -> None:
    session_id = await cinema.create_session()
    first = await cinema.reserve(session_id, cinema.users[0], ["2-3"])
    assert first.status_code == 201, first.text
    admin_auth = cinema.auth(cinema.admin_id)
    room_ids = []
    for name, rows, seats in (("Menor", 2, 2), ("Maior", 3, 4)):
        room = await cinema.http.post(
            f"{API}/cinemas/{cinema.cinema_id}/rooms",
            headers=admin_auth,
            json={"name": name, "row_count": rows, "seats_per_row": seats},
        )
        assert room.status_code == 201, room.text
        room_ids.append(room.json()["id"])

    smaller, larger = room_ids
    session_url = f"{API}/sessions/{session_id}"
    rejected = await cinema.http.put(
        session_url, headers=admin_auth, json={"room_id": smaller}
    )
    assert rejected.status_code == 409, rejected.text
    async with cinema.db() as db:
        original = await db.get(SessionModel, session_id)
        assert original.room_id == cinema.room_id

    moved = await cinema.http.put(
        session_url, headers=admin_auth, json={"room_id": larger}
    )
    assert moved.status_code == 200, moved.text
    assert await cinema.available(session_id) == ["1-1", "1-2", "1-3", "2-1", "2-2"]

    async with cinema.db() as db:
        updated = await db.get(SessionModel, session_id)
        assert updated.room_id == UUID(larger)
        assert (updated.seat_row_count, updated.seat_seats_per_row) == (2, 3)
    reservations, holds = await cinema.persisted(session_id)
    existing_id = UUID(first.json()["id"])
    assert [reservation.id for reservation in reservations] == [existing_id]
    assert holds == {(2, 3): existing_id}


async def test_legacy_seat_map_pages_keep_coordinates_and_availability(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    dimension = 2**31 - 1
    async with cinema.db.begin() as db:
        await db.execute(
            update(SessionModel)
            .where(SessionModel.id == session_id)
            .values(seat_row_count=dimension, seat_seats_per_row=dimension)
        )

    seat = f"{dimension}-1"
    assert (
        await cinema.reserve(session_id, cinema.users[0], [seat])
    ).status_code == 201

    url = f"{API}/sessions/{session_id}/seats"
    offset = (dimension - 1) * dimension
    response = await cinema.http.get(url, params={"offset": offset, "limit": 1})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "session_id": str(session_id),
        "available_seats": [],
        "next_offset": str(offset + 1),
    }

    response = await cinema.http.get(url, params={"offset": offset + 1, "limit": 2})
    assert response.json()["available_seats"] == [f"{dimension}-2", f"{dimension}-3"]

    response = await cinema.http.get(url, params={"offset": dimension**2 - 1})
    assert response.json()["available_seats"] == [f"{dimension}-{dimension}"]
    assert response.json()["next_offset"] is None

    response = await cinema.http.get(url, params={"offset": dimension**2})
    assert response.json()["available_seats"] == []
    assert response.json()["next_offset"] is None

    response = await cinema.http.get(url, params={"limit": 251})
    assert response.status_code == 422

    async with cinema.db.begin() as db:
        now = datetime.now(UTC)
        await db.execute(
            update(ReservationModel)
            .where(ReservationModel.session_id == session_id)
            .values(
                created_at=now - timedelta(minutes=11),
                expires_at=now - timedelta(minutes=1),
            )
        )

    response = await cinema.http.get(url, params={"offset": offset, "limit": 1})
    assert response.json()["available_seats"] == [seat]


async def test_concurrent_room_updates_validate_combined_capacity(
    cinema: CinemaTest,
) -> None:
    async with cinema.db.begin() as db:
        await db.execute(
            update(RoomModel)
            .where(RoomModel.id == cinema.room_id)
            .values(row_count=20, seats_per_row=20)
        )
    url = f"{API}/cinemas/{cinema.cinema_id}/rooms/{cinema.room_id}"
    headers = cinema.auth(cinema.admin_id)
    responses = await contend_for_row_lock(
        cinema,
        select(RoomModel.id).where(RoomModel.id == cinema.room_id),
        [
            cinema.http.put(url, headers=headers, json={"row_count": 100}),
            cinema.http.put(url, headers=headers, json={"seats_per_row": 100}),
        ],
    )
    assert sorted(response.status_code for response in responses) == [200, 422]
    async with cinema.db() as db:
        room = await db.get(RoomModel, cinema.room_id)
        assert room is not None
        assert room.row_count * room.seats_per_row == 2000


async def test_legacy_room_requires_repair_before_creating_new_session(
    cinema: CinemaTest,
) -> None:
    session_id = await cinema.create_session()
    async with cinema.db.begin() as db:
        await db.execute(
            update(RoomModel)
            .where(RoomModel.id == cinema.room_id)
            .values(row_count=101)
        )
    starts_at = datetime.now(UTC) + timedelta(hours=5)
    response = await cinema.http.post(
        f"{API}/sessions",
        headers=cinema.auth(cinema.admin_id),
        json={
            "movie_id": str(cinema.movie_id),
            "room_id": str(cinema.room_id),
            "starts_at": starts_at.isoformat(),
            "ends_at": (starts_at + timedelta(hours=1)).isoformat(),
            "price": "25.00",
        },
    )
    assert response.status_code == 409
    assert await cinema.available(session_id) == [
        "1-1",
        "1-2",
        "1-3",
        "2-1",
        "2-2",
        "2-3",
    ]
