from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.cinemas.infrastructure.models import CinemaModel, RoomModel
from app.movies.infrastructure.model import MovieModel
from app.reservations.domain.exceptions import (
    ReservationSessionNotFoundError,
    SeatsOccupiedError,
)
from app.reservations.domain.reservation import Reservation, ReservationSession, Seat
from app.reservations.infrastructure.models import ReservationModel, SeatHoldModel
from app.sessions.infrastructure.model import SessionModel


class SQLAlchemyReservationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_available_seats(self, session_id: UUID) -> list[Seat]:
        now = func.statement_timestamp()
        active_holds = (
            self._holds_with_expiration()
            .where(
                SeatHoldModel.session_id == session_id,
                ReservationModel.expires_at > now,
            )
            .subquery()
        )
        query = (
            self._session_query(session_id, now)
            .add_columns(active_holds.c.row_number, active_holds.c.seat_number)
            .outerjoin(active_holds, active_holds.c.session_id == SessionModel.id)
        )

        rows = (await self._db.execute(query)).all()
        if not rows:
            raise ReservationSessionNotFoundError("Sessão não encontrada.")

        session, is_catalog_active, observed_at, _, _ = rows[0]
        layout = self._to_reservation_session(session, is_catalog_active, observed_at)
        occupied = {
            Seat(row, number) for _, _, _, row, number in rows if row is not None
        }
        return layout.available_seats(occupied)

    async def create_reservation(
        self, session_id: UUID, user_id: UUID, seats: tuple[Seat, ...]
    ) -> Reservation:
        # Authentication may already have opened this request's transaction.
        try:
            reservation = await self._reserve(session_id, user_id, seats)
            await self._db.commit()
        except Exception:
            await self._db.rollback()
            raise
        return reservation

    async def _reserve(
        self, session_id: UUID, user_id: UUID, seats: tuple[Seat, ...]
    ) -> Reservation:
        # Writers serialize on the session row, including when no seat is held yet.
        locked_id = await self._db.scalar(
            select(SessionModel.id)
            .where(SessionModel.id == session_id)
            .with_for_update()
        )
        if locked_id is None:
            raise ReservationSessionNotFoundError("Sessão não encontrada.")

        query = self._session_query(session_id, func.clock_timestamp())
        session, is_catalog_active, observed_at = (await self._db.execute(query)).one()
        now = observed_at.astimezone(UTC)
        layout = self._to_reservation_session(session, is_catalog_active, now)
        layout.validate_seats(seats)

        holds = (
            await self._db.execute(
                self._holds_with_expiration().where(
                    SeatHoldModel.session_id == session_id,
                    tuple_(SeatHoldModel.row_number, SeatHoldModel.seat_number).in_(
                        [(seat.row, seat.number) for seat in seats]
                    ),
                )
            )
        ).all()
        if any(hold.expires_at > now for hold in holds):
            raise SeatsOccupiedError("Um ou mais assentos já estão ocupados.")

        if holds:
            await self._db.execute(
                delete(SeatHoldModel).where(
                    SeatHoldModel.session_id == session_id,
                    tuple_(SeatHoldModel.row_number, SeatHoldModel.seat_number).in_(
                        [(hold.row_number, hold.seat_number) for hold in holds]
                    ),
                )
            )

        reservation = Reservation(session_id, user_id, seats, now)
        self._db.add(
            ReservationModel(
                id=reservation.id,
                session_id=session_id,
                user_id=user_id,
                created_at=reservation.created_at,
                expires_at=reservation.expires_at,
            )
        )
        await self._db.flush()
        self._db.add_all(
            SeatHoldModel(
                session_id=session_id,
                row_number=seat.row,
                seat_number=seat.number,
                reservation_id=reservation.id,
            )
            for seat in seats
        )
        return reservation

    @staticmethod
    def _session_query(session_id: UUID, now):
        return (
            select(
                SessionModel,
                and_(RoomModel.is_active, CinemaModel.is_active, MovieModel.is_active),
                now,
            )
            .join(RoomModel, RoomModel.id == SessionModel.room_id)
            .join(CinemaModel, CinemaModel.id == RoomModel.cinema_id)
            .join(MovieModel, MovieModel.id == SessionModel.movie_id)
            .where(SessionModel.id == session_id)
        )

    @staticmethod
    def _holds_with_expiration():
        return select(
            SeatHoldModel.session_id,
            SeatHoldModel.row_number,
            SeatHoldModel.seat_number,
            ReservationModel.expires_at,
        ).join(
            ReservationModel,
            (ReservationModel.session_id == SeatHoldModel.session_id)
            & (ReservationModel.id == SeatHoldModel.reservation_id),
        )

    @staticmethod
    def _to_reservation_session(
        session: SessionModel, is_catalog_active: bool, now: datetime
    ) -> ReservationSession:
        layout = ReservationSession(
            id=session.id,
            starts_at=session.starts_at,
            is_active=session.is_active and is_catalog_active,
            row_count=session.seat_row_count,
            seats_per_row=session.seat_seats_per_row,
        )
        layout.ensure_eligible(now)
        return layout
