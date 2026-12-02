from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.users.application.account_email import (
    TOKEN_TTL,
    EmailPurpose,
    PublicEmailPurpose,
)
from app.users.domain.user import User
from app.users.infrastructure.models import EmailTokenModel, UserModel

EMAIL_COOLDOWN = timedelta(minutes=1)
CLEANUP_BATCH_SIZE = 100


class SQLAlchemyEmailTokenRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def issue(self, digest: str, email: str, purpose: PublicEmailPurpose) -> bool:
        async with self._db.begin():
            await self._clear_expired()
        async with self._db.begin():
            if await self._on_cooldown(email, purpose):
                return False
            subject = await self._db.scalar(
                select(UserModel)
                .where(UserModel.email == email)
                .with_for_update(read=True)
            )
            if purpose == "registration":
                if subject is not None:
                    return False
                self._add(digest, email, purpose, None)
                return True
            if subject is None or subject.recovery_disabled:
                return False
            self._add(digest, email, purpose, subject.id)
            return True

    async def issue_verification(self, digest: str, user: User) -> bool | None:
        # Keep the cooldown lock through token creation.
        if await self._on_cooldown(user.email, "email_verification"):
            return False
        subject = await self._lock_subject(user.id)
        if subject is None or subject.email != user.email:
            return None
        if subject.password_hash != user.password_hash:
            return None
        self._add(digest, user.email, "email_verification", user.id)
        await self._db.commit()
        return True

    async def is_valid(self, digest: str, purpose: EmailPurpose) -> bool:
        async with self._db.begin():
            matching_digest = await self._db.scalar(
                select(EmailTokenModel.digest).where(
                    EmailTokenModel.digest == digest,
                    EmailTokenModel.purpose == purpose,
                    EmailTokenModel.expires_at > func.clock_timestamp(),
                )
            )
            return matching_digest is not None

    async def register(self, digest: str, name: str, password_hash: str) -> bool:
        async with self._db.begin():
            token = await self._consume(digest, "registration")
            if token is None:
                return False
            user = User(name=name, email=token.email, password_hash=password_hash)
            inserted = await self._db.scalar(
                insert(UserModel)
                .values(
                    id=user.id,
                    name=user.name,
                    email=user.email,
                    password_hash=user.password_hash,
                    role=user.role,
                    recovery_disabled=False,
                )
                .on_conflict_do_nothing(index_elements=[UserModel.email])
                .returning(UserModel.id)
            )
            return inserted is not None

    async def reset_password(self, digest: str, password_hash: str) -> bool:
        async with self._db.begin():
            user_id = await self._db.scalar(
                select(EmailTokenModel.user_id).where(
                    EmailTokenModel.digest == digest,
                    EmailTokenModel.purpose == "password_reset",
                    EmailTokenModel.expires_at > func.clock_timestamp(),
                )
            )
            if user_id is None:
                return False
            subject = await self._lock_subject(user_id)
            if subject is None or subject.recovery_disabled:
                return False
            token = await self._consume(digest, "password_reset")
            if token is None or token.email != subject.email:
                return False
            subject.password_hash = password_hash
            await self._db.execute(
                delete(EmailTokenModel).where(EmailTokenModel.user_id == user_id)
            )
            return True

    async def verify_email(self, digest: str, user_id: UUID) -> bool:
        subject = await self._lock_subject(user_id)
        if subject is None:
            return False
        token = await self._consume(digest, "email_verification", user_id)
        if token is None or token.email != subject.email:
            return False
        subject.recovery_disabled = False
        await self._db.commit()
        return True

    async def _lock_subject(self, user_id: UUID) -> UserModel | None:
        return await self._db.scalar(
            select(UserModel)
            .where(UserModel.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def _add(
        self, digest: str, email: str, purpose: EmailPurpose, user_id: UUID | None
    ) -> None:
        self._db.add(
            EmailTokenModel(
                digest=digest,
                email=email,
                purpose=purpose,
                user_id=user_id,
                expires_at=func.clock_timestamp() + TOKEN_TTL,
            )
        )

    async def _consume(
        self, digest: str, purpose: EmailPurpose, user_id: UUID | None = None
    ) -> EmailTokenModel | None:
        query = delete(EmailTokenModel).where(
            EmailTokenModel.digest == digest,
            EmailTokenModel.purpose == purpose,
            EmailTokenModel.expires_at > func.clock_timestamp(),
        )
        if user_id is not None:
            query = query.where(EmailTokenModel.user_id == user_id)
        return await self._db.scalar(query.returning(EmailTokenModel))

    async def _on_cooldown(self, email: str, purpose: EmailPurpose) -> bool:
        # Serialize issue decisions across application instances.
        await self._db.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"{purpose}:{email}", 0)
                )
            )
        )
        recent_digest = await self._db.scalar(
            select(EmailTokenModel.digest)
            .where(
                EmailTokenModel.email == email,
                EmailTokenModel.purpose == purpose,
                EmailTokenModel.expires_at
                > func.statement_timestamp() + (TOKEN_TTL - EMAIL_COOLDOWN),
            )
            .limit(1)
        )
        return recent_digest is not None

    async def _clear_expired(self) -> None:
        expired = (
            select(EmailTokenModel.digest)
            .where(EmailTokenModel.expires_at <= func.statement_timestamp())
            .order_by(EmailTokenModel.expires_at)
            .limit(CLEANUP_BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        await self._db.execute(
            delete(EmailTokenModel).where(EmailTokenModel.digest.in_(expired))
        )
