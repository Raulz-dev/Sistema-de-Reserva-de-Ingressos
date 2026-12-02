from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.users.domain.enums import UserRole

EMAIL_REQUEST_MESSAGE = "Se o endereço for elegível, enviaremos instruções por e-mail."
INVALID_TOKEN_MESSAGE = "Código inválido ou expirado."


class UserResponse(BaseModel):
    id: UUID
    name: str
    email: str
    role: UserRole


class EmailRequest(BaseModel):
    email: EmailStr


class TokenRequest(BaseModel):
    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


class CreateUserRequest(TokenRequest):
    name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=8, max_length=128)


class ResetPasswordRequest(TokenRequest):
    new_password: str = Field(min_length=8, max_length=128)


class CurrentPasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)


class UpdateUserRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    email: EmailStr | None = None
    role: UserRole | None = None


class ChangePasswordRequest(CurrentPasswordRequest):
    email: EmailStr
    new_password: str = Field(min_length=8, max_length=128)
    new_password_confirmation: str = Field(
        min_length=8,
        max_length=128,
    )


class ChangePasswordResponse(BaseModel):
    message: str


class LoginUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class LoginUserResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
