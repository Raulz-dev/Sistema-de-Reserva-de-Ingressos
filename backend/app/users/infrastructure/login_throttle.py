from datetime import timedelta
from hashlib import sha256
from hmac import new as hmac_new
from math import ceil

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    String,
    Table,
    case,
    delete,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import Base

IP_LIMIT = 30
ACCOUNT_LIMIT = 5
WINDOW = timedelta(minutes=5)

login_attempts = Table(
    "login_attempts",
    Base.metadata,
    Column("key", String(66), primary_key=True),
    Column("attempts", Integer, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
)


class PostgreSQLLoginThrottle:
    def __init__(self, db: AsyncSession, secret: str) -> None:
        self._db = db
        self._secret = secret.encode()

    async def retry_after(self, ip: str, email: str) -> int | None:
        async with self._db.begin():
            # Serialize consistently, and avoid touching accounts from a blocked IP.
            retry_after = await self._take("i", ip, IP_LIMIT)
            if retry_after is None:
                retry_after = await self._take("a", email.casefold(), ACCOUNT_LIMIT)
            await self._delete_expired()
        return retry_after

    async def _take(self, namespace: str, value: str, limit: int) -> int | None:
        digest = hmac_new(self._secret, f"{namespace}:{value}".encode(), sha256)
        key = f"{namespace}:{digest.hexdigest()}"
        counters = login_attempts.c
        now = func.clock_timestamp()
        expired = counters.expires_at <= now
        query = (
            insert(login_attempts)
            .values(key=key, attempts=1, expires_at=now + WINDOW)
            .on_conflict_do_update(
                index_elements=[counters.key],
                set_={
                    "attempts": case((expired, 1), else_=counters.attempts + 1),
                    "expires_at": case(
                        (expired, now + WINDOW), else_=counters.expires_at
                    ),
                },
                where=or_(expired, counters.attempts < limit),
            )
            .returning(counters.attempts)
        )
        if await self._db.scalar(query) is not None:
            return None
        remaining = await self._db.scalar(
            select(func.extract("epoch", counters.expires_at - now)).where(
                counters.key == key
            )
        )
        return max(1, ceil(remaining))

    async def _delete_expired(self) -> None:
        counters = login_attempts.c
        expired_keys = (
            select(counters.key)
            .where(counters.expires_at <= func.statement_timestamp())
            .order_by(counters.expires_at)
            .limit(32)
            .with_for_update(skip_locked=True)
        )
        await self._db.execute(
            delete(login_attempts).where(counters.key.in_(expired_keys))
        )
