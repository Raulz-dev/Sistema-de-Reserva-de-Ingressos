from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status

from app.users.application.change_password import ChangePassword
from app.users.application.get_user_by_id import GetUserById
from app.users.application.list_all_users import ListUsers
from app.users.application.update_user import UpdateUser
from app.users.domain.enums import UserRole
from app.users.domain.exceptions import (
    InvalidCredentialsError,
    InvalidUserNameError,
    PasswordMismatchError,
    UserEmailAlreadyExistsError,
    UserNotFoundError,
)
from app.users.domain.user import User
from app.users.presentation.dependencies import (
    AccountEmailDependency,
    EmailRequestWorker,
    get_change_password,
    get_current_user,
    get_list_all_user,
    get_update_user,
    get_user_by_id,
    get_user_for_reauthentication,
    require_admin,
)
from app.users.presentation.schemas import (
    EMAIL_REQUEST_MESSAGE,
    INVALID_TOKEN_MESSAGE,
    ChangePasswordRequest,
    ChangePasswordResponse,
    CreateUserRequest,
    EmailRequest,
    UpdateUserRequest,
    UserResponse,
)

router = APIRouter(prefix="/users", tags=["Users"])


def to_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
    )


@router.get("", response_model=list[UserResponse], status_code=status.HTTP_200_OK)
async def list_users(
    use_case: Annotated[ListUsers, Depends(get_list_all_user)],
    _: Annotated[User, Depends(require_admin)],
) -> list[UserResponse]:

    users = await use_case.execute()

    return [to_response(user) for user in users]


@router.get("/{user_id}", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def get_user(
    user_id: UUID,
    use_case: Annotated[GetUserById, Depends(get_user_by_id)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserResponse:
    if current_user.id != user_id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Você não tem permissão para acessar este usuário",
        )

    try:
        user = await use_case.execute(user_id)
    except UserNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error

    return to_response(user)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def request_registration(
    data: EmailRequest,
    worker: EmailRequestWorker,
    background: BackgroundTasks,
) -> ChangePasswordResponse:
    background.add_task(worker, data.email, "registration")
    return ChangePasswordResponse(message=EMAIL_REQUEST_MESSAGE)


@router.post("/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_registration(
    data: CreateUserRequest, use_case: AccountEmailDependency
) -> Response:
    try:
        created = await use_case.register(data.token, data.name, data.password)
    except InvalidUserNameError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from error
    if not created:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, INVALID_TOKEN_MESSAGE)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{user_id}", response_model=UserResponse, status_code=status.HTTP_200_OK)
async def update_user(
    user_id: UUID,
    data: UpdateUserRequest,
    use_case: Annotated[UpdateUser, Depends(get_update_user)],
    _: Annotated[User, Depends(require_admin)],
) -> UserResponse:

    try:
        user = await use_case.execute(
            user_id=user_id, name=data.name, email=data.email, role=data.role
        )
    except UserNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except UserEmailAlreadyExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error

    return to_response(user)


@router.put(
    "/change_password/{user_id}",
    response_model=ChangePasswordResponse,
    status_code=status.HTTP_200_OK,
)
async def change_password(
    user_id: UUID,
    data: ChangePasswordRequest,
    use_case: Annotated[ChangePassword, Depends(get_change_password)],
    current_user: Annotated[User, Depends(get_user_for_reauthentication)],
) -> ChangePasswordResponse:
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Você só pode alterar a própria senha",
        )

    try:
        await use_case.execute(
            user_id,
            email=data.email,
            current_password=data.current_password,
            new_password=data.new_password,
            new_password_confirmation=data.new_password_confirmation,
        )
    except UserNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except (InvalidCredentialsError, PasswordMismatchError) as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error

    return ChangePasswordResponse(message="Senha Alterada com sucesso")
