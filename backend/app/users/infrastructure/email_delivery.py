import logging
import smtplib
import ssl
from email.message import EmailMessage
from functools import cache
from typing import Protocol

from pydantic import EmailStr, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.users.application.account_email import EMAIL_TOKEN_TTL_MINUTES, EmailPurpose

logger = logging.getLogger(__name__)


class EmailDelivery(Protocol):
    def send(self, email: str, purpose: EmailPurpose, token: str) -> None: ...


class EmailSettings(BaseSettings):
    host: str | None = None
    port: int = 587
    from_email: EmailStr | None = None
    username: str | None = None
    password: SecretStr | None = None

    model_config = SettingsConfigDict(
        env_prefix="SMTP_", env_file=".env", extra="ignore"
    )

    @model_validator(mode="after")
    def validate_transport(self):
        if bool(self.host) != bool(self.from_email):
            raise ValueError("Configure SMTP_HOST e SMTP_FROM_EMAIL juntos")
        if bool(self.username) != bool(self.password):
            raise ValueError("Configure SMTP_USERNAME e SMTP_PASSWORD juntos")
        return self


class SMTPEmailDelivery:
    def __init__(self, settings: EmailSettings) -> None:
        self._settings = settings

    def send(self, email: str, purpose: EmailPurpose, token: str) -> None:
        config = self._settings
        if not config.host or not config.from_email:
            logger.warning("Entrega de e-mail de conta indisponível: configure SMTP.")
            return

        subjects = {
            "registration": "Confirme seu cadastro",
            "password_reset": "Redefina sua senha",
            "email_verification": "Confirme seu endereço de e-mail",
        }
        message = EmailMessage()
        message["From"] = config.from_email
        message["To"] = email
        message["Subject"] = subjects[purpose]
        message.set_content(
            "Use o código abaixo na tela que solicitou a confirmação. "
            f"Ele é válido por {EMAIL_TOKEN_TTL_MINUTES} minutos e pode ser usado uma vez.\n\n"
            f"{token}\n\n"
            "Se você não fez essa solicitação, ignore este e-mail."
        )
        try:
            with smtplib.SMTP(config.host, config.port, timeout=10) as client:
                client.starttls(context=ssl.create_default_context())
                if config.username and config.password:
                    client.login(config.username, config.password.get_secret_value())
                client.send_message(message)
        except OSError:
            logger.warning("Falha no envio de e-mail de conta via SMTP.")


@cache
def get_email_delivery() -> EmailDelivery:
    return SMTPEmailDelivery(EmailSettings())
