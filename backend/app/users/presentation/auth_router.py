from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.database.session import get_db
from app.users.application.login_user import Login
from app.users.domain.exceptions import InvalidCredentialsError
from app.users.infrastructure.login_throttle import PostgreSQLLoginThrottle
from app.users.presentation.dependencies import get_login_user
from app.users.presentation.schemas import LoginUserRequest, LoginUserResponse

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/login", response_model=LoginUserResponse, status_code=status.HTTP_200_OK)
async def login(
    data: LoginUserRequest,
    request: Request,
    use_case: Annotated[Login, Depends(get_login_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LoginUserResponse:
    # The ASGI server resolves this address using its trusted proxy configuration.
    ip = request.client.host if request.client else "unknown"
    retry_after = await PostgreSQLLoginThrottle(db, settings.jwt_secret).retry_after(
        ip, data.email
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas de login. Tente novamente mais tarde",
            headers={"Retry-After": str(retry_after)},
        )

    try:
        access_token = await use_case.execute(data.email, data.password)
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    return LoginUserResponse(access_token=access_token)
