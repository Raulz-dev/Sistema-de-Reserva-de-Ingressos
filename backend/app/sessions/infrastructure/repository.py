from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cinemas.infrastructure.models import RoomModel
from app.sessions.domain.exceptions import (
    SessionConflictError,
    SessionRoomNotFoundError,
)
from app.sessions.domain.repository import SessionRepository
from app.sessions.domain.session import Session
from app.sessions.infrastructure.model import SessionModel


class SQLAlchemySessionRepository(SessionRepository):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create_session(self, session: Session) -> Session:
        dimensions = await self._get_room_dimensions(session.room_id)
        model = self._to_model(session, *dimensions)
        self._db.add(model)
        await self._db.commit()
        await self._db.refresh(model)
        return self._to_domain(model)

    async def find_session_by_id(self, session_id: UUID) -> Session | None:
        model = await self._db.scalar(
            select(SessionModel).where(
                SessionModel.id == session_id, SessionModel.is_active.is_(True)
            )
        )
        return None if model is None else self._to_domain(model)

    async def list_sessions(self) -> list[Session]:
        result = await self._db.scalars(
            select(SessionModel)
            .where(SessionModel.is_active.is_(True))
            .order_by(SessionModel.starts_at)
        )
        return [self._to_domain(model) for model in result.all()]

    async def has_room_conflict(
        self,
        room_id: UUID,
        starts_at: datetime,
        ends_at: datetime,
        exclude_session_id: UUID | None = None,
    ) -> bool:
        query = select(SessionModel.id).where(
            SessionModel.room_id == room_id,
            SessionModel.is_active.is_(True),
            SessionModel.starts_at < ends_at,
            SessionModel.ends_at > starts_at,
        )
        if exclude_session_id is not None:
            query = query.where(SessionModel.id != exclude_session_id)
        return await self._db.scalar(query) is not None

    async def update_session(self, session: Session) -> Session:
        model = await self._db.scalar(
            select(SessionModel)
            .where(SessionModel.id == session.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if model is None:
            return session
        if model.room_id != session.room_id:
            rows, seats_per_row = await self._get_room_dimensions(session.room_id)
            if rows < model.seat_row_count or seats_per_row < model.seat_seats_per_row:
                raise SessionConflictError(
                    "O mapa de assentos da sessão não cabe na sala de destino."
                )
        model.movie_id = session.movie_id
        model.room_id = session.room_id
        model.starts_at = session.starts_at
        model.ends_at = session.ends_at
        model.price = session.price
        model.is_active = session.is_active
        await self._db.commit()
        await self._db.refresh(model)
        return self._to_domain(model)

    async def _get_room_dimensions(self, room_id: UUID) -> tuple[int, int]:
        dimensions = (
            await self._db.execute(
                select(RoomModel.row_count, RoomModel.seats_per_row)
                .where(RoomModel.id == room_id, RoomModel.is_active.is_(True))
                .with_for_update(read=True)
            )
        ).one_or_none()
        if dimensions is None:
            raise SessionRoomNotFoundError("Sala ativa não encontrada.")
        return dimensions.row_count, dimensions.seats_per_row

    @staticmethod
    def _to_model(
        session: Session, seat_row_count: int, seat_seats_per_row: int
    ) -> SessionModel:
        return SessionModel(
            id=session.id,
            movie_id=session.movie_id,
            room_id=session.room_id,
            seat_row_count=seat_row_count,
            seat_seats_per_row=seat_seats_per_row,
            starts_at=session.starts_at,
            ends_at=session.ends_at,
            price=session.price,
            is_active=session.is_active,
        )

    @staticmethod
    def _to_domain(model: SessionModel) -> Session:
        return Session(
            id=model.id,
            movie_id=model.movie_id,
            room_id=model.room_id,
            starts_at=model.starts_at,
            ends_at=model.ends_at,
            price=model.price,
            is_active=model.is_active,
        )
