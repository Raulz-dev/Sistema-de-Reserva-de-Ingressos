from uuid import UUID

from anyio import to_thread

from app.security.password import PasswordHasher, password_work_limiter
from app.users.domain.exceptions import (
    InvalidCredentialsError,
    PasswordMismatchError,
    UserNotFoundError,
)
from app.users.domain.repository import UserRepository


class ChangePassword:
    def __init__(self, repository: UserRepository, password_hasher: PasswordHasher):
        self._repository = repository
        self._password_hasher = password_hasher

    async def execute(
        self,
        user_id: UUID,
        email: str,
        current_password: str,
        new_password: str,
        new_password_confirmation: str,
    ) -> None:
        user = await self._repository.find_by_id(user_id)

        if user is None:
            raise UserNotFoundError("Usuário não encontrado.")

        if user.email != email:
            raise InvalidCredentialsError("E-mail ou credenciais inválidas.")

        if new_password != new_password_confirmation:
            raise PasswordMismatchError("As senhas não coincidem.")

        valid = await to_thread.run_sync(
            self._password_hasher.verify,
            current_password,
            user.password_hash,
            limiter=password_work_limiter,
        )
        if not valid:
            raise InvalidCredentialsError("E-mail ou credenciais inválidas.")

        password_hash = await to_thread.run_sync(
            self._password_hasher.hash, new_password, limiter=password_work_limiter
        )
        if not await self._repository.change_password(
            user.id, user.password_hash, password_hash
        ):
            raise InvalidCredentialsError("E-mail ou credenciais inválidas.")
