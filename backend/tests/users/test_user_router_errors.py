from uuid import uuid7

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.users.domain.enums import UserRole
from app.users.domain.exceptions import (
    InvalidCredentialsError,
    PasswordMismatchError,
    UserEmailAlreadyExistsError,
    UserNotFoundError,
)
from app.users.domain.user import User
from app.users.presentation.router import change_password, get_user, update_user
from app.users.presentation.schemas import ChangePasswordRequest, UpdateUserRequest


class RaisingUseCase:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def execute(self, *args, **kwargs):
        raise self.error


def make_user() -> User:
    return User("Usuário Teste", "user@example.com", "hash", UserRole.USER)


@pytest.mark.asyncio
async def test_get_user_maps_not_found_to_404() -> None:
    current_user = make_user()

    with pytest.raises(HTTPException) as captured:
        await get_user(
            current_user.id,
            RaisingUseCase(UserNotFoundError("Usuário não encontrado.")),
            current_user,
        )

    assert captured.value.status_code == 404


@pytest.mark.asyncio
async def test_update_user_maps_not_found_to_404() -> None:
    with pytest.raises(HTTPException) as captured:
        await update_user(
            uuid7(),
            UpdateUserRequest(name="Novo Nome"),
            RaisingUseCase(UserNotFoundError("Usuário não encontrado.")),
            make_user(),
        )

    assert captured.value.status_code == 404


@pytest.mark.asyncio
async def test_update_user_maps_duplicate_email_to_409() -> None:
    with pytest.raises(HTTPException) as captured:
        await update_user(
            uuid7(),
            UpdateUserRequest(name="Novo Nome", email="used@example.com"),
            RaisingUseCase(UserEmailAlreadyExistsError("Email já cadastrado!")),
            make_user(),
        )

    assert captured.value.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        InvalidCredentialsError("E-mail ou credenciais inválidas."),
        PasswordMismatchError("As senhas não coincidem."),
    ],
)
async def test_change_password_maps_invalid_request_to_400(error: Exception) -> None:
    current_user = make_user()
    request = ChangePasswordRequest(
        email=current_user.email,
        current_password="senhaAtual123",
        new_password="novaSenha123",
        new_password_confirmation="novaSenha123",
    )

    with pytest.raises(HTTPException) as captured:
        await change_password(
            current_user.id,
            request,
            RaisingUseCase(error),
            current_user,
        )

    assert captured.value.status_code == 400


@pytest.mark.asyncio
async def test_change_password_maps_not_found_to_404() -> None:
    current_user = make_user()
    request = ChangePasswordRequest(
        email=current_user.email,
        current_password="senhaAtual123",
        new_password="novaSenha123",
        new_password_confirmation="novaSenha123",
    )

    with pytest.raises(HTTPException) as captured:
        await change_password(
            current_user.id,
            request,
            RaisingUseCase(UserNotFoundError("Usuário não encontrado.")),
            current_user,
        )

    assert captured.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "payload", "secrets", "error_locations"),
    [
        (
            "/users/confirm",
            {"name": "Pessoa Teste", "password": "pw-test", "token": "token-cadastro"},
            ("pw-test", "token-cadastro"),
            {("body", "password"), ("body", "token")},
        ),
        (
            "/auth/password-reset/confirm",
            {"new_password": "pw-demo", "token": "token-reset"},
            ("pw-demo", "token-reset"),
            {("body", "new_password"), ("body", "token")},
        ),
        (
            "/auth/password-reset/confirm",
            [{"new_password": "senha-ficticia", "token": "token-ficticio"}],
            ("senha-ficticia", "token-ficticio"),
            {("body",)},
        ),
        (
            "/auth/login",
            {"email": "conta@example.com", "password": "senha-teste" * 12},
            ("senha-teste",),
            {("body", "password")},
        ),
    ],
)
async def test_validation_does_not_echo_credentials(
    path, payload, secrets, error_locations
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(f"/api/v1{path}", json=payload)

    assert response.status_code == 422
    assert all(secret not in response.text for secret in secrets)
    details = response.json()["detail"]
    assert {tuple(error["loc"]) for error in details} == error_locations
    assert all(set(error) == {"loc", "msg", "type"} for error in details)
