from anyio import to_thread

from app.security.jwt import JWTService
from app.security.password import (
    DUMMY_PASSWORD_HASH,
    PasswordHasher,
    password_work_limiter,
)
from app.users.domain.exceptions import InvalidCredentialsError
from app.users.domain.repository import UserRepository


class Login:
    def __init__(
        self,
        repository: UserRepository,
        password_hasher: PasswordHasher,
        jwt_service: JWTService,
    ):
        self._repository = repository
        self._password_hasher = password_hasher
        self._jwt_service = jwt_service

    async def execute(self, email: str, password: str) -> str:
        user = await self._repository.find_by_email(email)
        verified = await to_thread.run_sync(
            self._password_hasher.verify,
            password,
            user.password_hash if user else DUMMY_PASSWORD_HASH,
            limiter=password_work_limiter,
        )
        if user is None or not verified:
            raise InvalidCredentialsError("Credenciais inválidas")

        return self._jwt_service.create_token(user.id)
