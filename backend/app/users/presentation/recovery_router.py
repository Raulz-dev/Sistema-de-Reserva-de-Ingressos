from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status

from app.users.domain.exceptions import InvalidCredentialsError
from app.users.domain.user import User
from app.users.presentation.dependencies import (
    AccountEmailDependency,
    EmailDeliveryDependency,
    EmailRequestWorker,
    get_current_user,
    get_user_for_reauthentication,
)
from app.users.presentation.schemas import (
    EMAIL_REQUEST_MESSAGE,
    INVALID_TOKEN_MESSAGE,
    ChangePasswordResponse,
    CurrentPasswordRequest,
    EmailRequest,
    ResetPasswordRequest,
    TokenRequest,
)

router = APIRouter(prefix="/auth", tags=["Auth"])
CurrentUserDependency = Annotated[User, Depends(get_current_user)]


@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
async def request_password_reset(
    data: EmailRequest,
    worker: EmailRequestWorker,
    background: BackgroundTasks,
) -> ChangePasswordResponse:
    background.add_task(worker, data.email, "password_reset")
    return ChangePasswordResponse(message=EMAIL_REQUEST_MESSAGE)


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    data: ResetPasswordRequest, use_case: AccountEmailDependency
) -> Response:
    if not await use_case.reset_password(data.token, data.new_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, INVALID_TOKEN_MESSAGE)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/email-verification/request", status_code=status.HTTP_202_ACCEPTED)
async def request_email_verification(
    data: CurrentPasswordRequest,
    use_case: AccountEmailDependency,
    delivery: EmailDeliveryDependency,
    background: BackgroundTasks,
    user: Annotated[User, Depends(get_user_for_reauthentication)],
) -> ChangePasswordResponse:
    try:
        token = await use_case.issue_verification(user, data.current_password)
    except InvalidCredentialsError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    if token:
        background.add_task(delivery.send, user.email, "email_verification", token)
    return ChangePasswordResponse(message=EMAIL_REQUEST_MESSAGE)


@router.post("/email-verification/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def verify_email(
    data: TokenRequest, use_case: AccountEmailDependency, user: CurrentUserDependency
) -> Response:
    if not await use_case.verify_email(data.token, user.id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, INVALID_TOKEN_MESSAGE)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
