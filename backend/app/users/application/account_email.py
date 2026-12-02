from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal, Protocol
from uuid import UUID

from anyio import to_thread

from app.security.password import PasswordHasher, password_work_limiter
from app.users.domain.exceptions import InvalidCredentialsError
from app.users.domain.user import User

EMAIL_TOKEN_TTL_MINUTES = 15
TOKEN_TTL = timedelta(minutes=EMAIL_TOKEN_TTL_MINUTES)


PublicEmailPurpose = Literal["registration", "password_reset"]
EmailPurpose = Literal["registration", "password_reset", "email_verification"]


class EmailTokenRepository(Protocol):
    async def issue(
        self, digest: str, email: str, purpose: PublicEmailPurpose
    ) -> bool: ...

    async def is_valid(self, digest: str, purpose: EmailPurpose) -> bool: ...

    async def register(self, digest: str, name: str, password_hash: str) -> bool: ...

    async def reset_password(self, digest: str, password_hash: str) -> bool: ...

    async def issue_verification(self, digest: str, user: User) -> bool | None: ...

    async def verify_email(self, digest: str, user_id: UUID) -> bool: ...


class AccountEmail:
    def __init__(self, repository: EmailTokenRepository, hasher: PasswordHasher):
        self._repository = repository
        self._hasher = hasher

    async def issue(self, email: str, purpose: PublicEmailPurpose) -> str | None:
        token = token_urlsafe(32)
        if await self._repository.issue(self._digest(token), email, purpose):
            return token
        return None

    async def register(self, token: str, name: str, password: str) -> bool:
        digest = self._digest(token)
        if not await self._repository.is_valid(digest, "registration"):
            return False
        password_hash = await to_thread.run_sync(
            self._hasher.hash, password, limiter=password_work_limiter
        )
        return await self._repository.register(digest, name, password_hash)

    async def reset_password(self, token: str, password: str) -> bool:
        digest = self._digest(token)
        if not await self._repository.is_valid(digest, "password_reset"):
            return False
        password_hash = await to_thread.run_sync(
            self._hasher.hash, password, limiter=password_work_limiter
        )
        return await self._repository.reset_password(digest, password_hash)

    async def issue_verification(self, user: User, password: str) -> str | None:
        if not await to_thread.run_sync(
            self._hasher.verify,
            password,
            user.password_hash,
            limiter=password_work_limiter,
        ):
            raise InvalidCredentialsError("Credenciais inválidas.")
        token = token_urlsafe(32)
        issued = await self._repository.issue_verification(self._digest(token), user)
        if issued is None:
            raise InvalidCredentialsError("Credenciais inválidas.")
        return token if issued else None

    async def verify_email(self, token: str, user_id: UUID) -> bool:
        return await self._repository.verify_email(self._digest(token), user_id)

    @staticmethod
    def _digest(token: str) -> str:
        return sha256(token.encode("utf-8")).hexdigest()
