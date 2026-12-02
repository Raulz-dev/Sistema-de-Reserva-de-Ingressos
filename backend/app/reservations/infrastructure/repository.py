from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    and_,
    cast,
    column,
    delete,
    func,
    select,
    true,
    tuple_,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.cinemas.infrastructure.models import CinemaModel, RoomModel
from app.movies.infrastructure.model import MovieModel
from app.reservations.domain.exceptions import (
    ReservationSessionNotFoundError,
    SeatQuotaExceededError,
    SeatsOccupiedError,
)
from app.reservations.domain.limits import MAX_SEATS_PER_ACCOUNT_PER_SESSION
from app.reservations.domain.reservation import (
    AvailableSeatPage,
    Reservation,
    ReservationSession,
    Seat,
)
from app.reservations.infrastructure.models import ReservationModel, SeatHoldModel
from app.sessions.infrastructure.model import SessionModel


class SQLAlchemyReservationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_available_seats(
        self, session_id: UUID, offset: int, limit: int
    ) -> AvailableSeatPage:
        now = func.statement_timestamp()
        seats_per_row = cast(SessionModel.seat_seats_per_row, BigInteger)
        capacity = SessionModel.seat_row_count * seats_per_row
        positions = (
            func.generate_series(
                cast(offset, BigInteger),
                func.least(capacity, cast(offset + limit, BigInteger)) - 1,
            )
            .table_valued(column("position", BigInteger))
            .render_derived()
            .lateral()
        )
        row_number = positions.c.position // seats_per_row + 1
        seat_number = positions.c.position % seats_per_row + 1
        occupied = (
            self._holds_with_expiration()
            .where(
                SeatHoldModel.session_id == session_id,
                SeatHoldModel.row_number == row_number,
                SeatHoldModel.seat_number == seat_number,
                ReservationModel.expires_at > now,
            )
            .with_only_columns(true())
            .correlate(positions, SessionModel)
            .limit(1)
            .scalar_subquery()
        )
        query = (
            self._session_query(session_id, now)
            .add_columns(row_number, seat_number, occupied)
            .outerjoin(positions, true())
            .order_by(positions.c.position)
        )
        rows = (await self._db.execute(query)).all()
        if not rows:
            raise ReservationSessionNotFoundError("Sessão não encontrada.")

        session, is_catalog_active, observed_at, _, _, _ = rows[0]
        layout = self._to_reservation_session(session, is_catalog_active, observed_at)
        next_offset = offset + limit
        return AvailableSeatPage(
            seats=[
                Seat(row, number)
                for _, _, _, row, number, is_occupied in rows
                if row is not None and not is_occupied
            ],
            next_offset=(
                next_offset
                if next_offset < layout.row_count * layout.seats_per_row
                else None
            ),
        )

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

        active_holds = await self._db.execute(
            self._holds_with_expiration()
            .where(
                SeatHoldModel.session_id == session_id,
                ReservationModel.user_id == user_id,
                ReservationModel.expires_at > now,
            )
            .limit(MAX_SEATS_PER_ACCOUNT_PER_SESSION)
        )
        if len(active_holds.all()) + len(seats) > MAX_SEATS_PER_ACCOUNT_PER_SESSION:
            raise SeatQuotaExceededError(
                f"Cada conta pode ter até {MAX_SEATS_PER_ACCOUNT_PER_SESSION} "
                "assentos ativos por sessão."
            )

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
