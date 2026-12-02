import logging
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config.settings import settings
from app.database.session import AsyncSessionLocal, get_db
from app.security.jwt import JWTService
from app.security.password import PasswordHasher
from app.users.application.account_email import AccountEmail, PublicEmailPurpose
from app.users.application.change_password import ChangePassword
from app.users.application.get_user_by_id import GetUserById
from app.users.application.list_all_users import ListUsers
from app.users.application.login_user import Login
from app.users.application.update_user import UpdateUser
from app.users.domain.enums import UserRole
from app.users.domain.user import User
from app.users.infrastructure.email_delivery import EmailDelivery, get_email_delivery
from app.users.infrastructure.email_token_repository import (
    SQLAlchemyEmailTokenRepository,
)
from app.users.infrastructure.login_throttle import PostgreSQLLoginThrottle
from app.users.infrastructure.repository import SQLAlchemyUserRepository

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


def get_user_repository(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> SQLAlchemyUserRepository:
    return SQLAlchemyUserRepository(db)


def get_jwt_service() -> JWTService:
    return JWTService(
        secret_key=settings.jwt_secret,
        expiration_minutes=settings.token_expiration_minutes,
        algorithm=settings.algorithm,
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
    jwt_service: Annotated[JWTService, Depends(get_jwt_service)],
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido ou expirado",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        payload = jwt_service.decode_token(credentials.credentials)
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise TypeError
        user_id = UUID(subject)
    except (TypeError, ValueError) as error:
        raise unauthorized from error

    user = await repository.find_by_id(user_id)

    if user is None:
        raise unauthorized

    return user


async def get_user_for_reauthentication(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    # Authentication has finished its read-only transaction on the shared session.
    await db.rollback()
    ip = request.client.host if request.client else "unknown"
    retry_after = await PostgreSQLLoginThrottle(db, settings.jwt_secret).retry_after(
        ip, user.email
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas. Tente novamente mais tarde",
            headers={"Retry-After": str(retry_after)},
        )
    return user


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso permitido apenas para administradores",
        )

    return current_user


def get_account_email(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AccountEmail:
    return AccountEmail(SQLAlchemyEmailTokenRepository(db), PasswordHasher())


AccountEmailDependency = Annotated[AccountEmail, Depends(get_account_email)]
EmailDeliveryDependency = Annotated[EmailDelivery, Depends(get_email_delivery)]


def get_email_request_worker(
    delivery: EmailDeliveryDependency,
) -> Callable[[str, PublicEmailPurpose], Awaitable[None]]:
    async def issue_and_send(email: str, purpose: PublicEmailPurpose) -> None:
        try:
            async with AsyncSessionLocal() as db:
                account = AccountEmail(
                    SQLAlchemyEmailTokenRepository(db), PasswordHasher()
                )
                token = await account.issue(email, purpose)
        except SQLAlchemyError:
            logger.error("Falha ao emitir código de conta.")
            return
        if token:
            await run_in_threadpool(delivery.send, email, purpose, token)

    return issue_and_send


EmailRequestWorker = Annotated[
    Callable[[str, PublicEmailPurpose], Awaitable[None]],
    Depends(get_email_request_worker),
]


def get_list_all_user(
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
) -> ListUsers:
    return ListUsers(repository)


def get_update_user(
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
) -> UpdateUser:
    return UpdateUser(repository)


def get_user_by_id(
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
) -> GetUserById:
    return GetUserById(repository)


def get_change_password(
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
) -> ChangePassword:
    password_hasher = PasswordHasher()

    return ChangePassword(repository, password_hasher)


def get_login_user(
    repository: Annotated[SQLAlchemyUserRepository, Depends(get_user_repository)],
) -> Login:
    password_hasher = PasswordHasher()

    jwt_service = get_jwt_service()
    return Login(
        repository=repository, password_hasher=password_hasher, jwt_service=jwt_service
    )
