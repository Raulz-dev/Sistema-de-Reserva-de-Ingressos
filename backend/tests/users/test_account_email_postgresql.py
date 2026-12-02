import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid7

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.models import Base
from app.database.session import get_db
from app.main import app
from app.security.jwt import JWTService
from app.security.password import PasswordHasher
from app.users.application.account_email import EmailPurpose
from app.users.application.update_user import UpdateUser
from app.users.domain.enums import UserRole
from app.users.infrastructure.email_delivery import get_email_delivery
from app.users.infrastructure.models import EmailTokenModel, UserModel
from app.users.infrastructure.repository import SQLAlchemyUserRepository
from app.users.presentation import dependencies
from app.users.presentation.dependencies import get_jwt_service

API = "/api/v1"
ACCOUNT_EMAIL = "cinema@example.com"
CURRENT_PASSWORD = "Senha original"
NEW_PASSWORD = "Nova senha segura"


@dataclass
class Mailbox:
    messages: list[tuple[str, EmailPurpose, str]] = field(default_factory=list)

    def send(self, email: str, purpose: EmailPurpose, token: str) -> None:
        self.messages.append((email, purpose, token))

    def token(self, email: str, purpose: EmailPurpose) -> str:
        return next(
            token
            for recipient, kind, token in reversed(self.messages)
            if recipient == email and kind == purpose
        )


@dataclass
class Accounts:
    http: AsyncClient
    db: async_sessionmaker[AsyncSession]
    jwt: JWTService
    mailbox: Mailbox
    application_name: str

    async def create_account(
        self, email: str = ACCOUNT_EMAIL, *, verified: bool = True
    ) -> UUID:
        async with self.db.begin() as db:
            user = UserModel(
                name="Usuário Teste",
                email=email,
                password_hash=PasswordHasher().hash(CURRENT_PASSWORD),
                role=UserRole.USER,
                recovery_disabled=not verified,
            )
            db.add(user)
            await db.flush()
            return user.id

    def auth(self, user_id: UUID) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.jwt.create_token(user_id)}"}

    async def request_reset(self, email: str = ACCOUNT_EMAIL) -> Response:
        return await self.http.post(
            f"{API}/auth/password-reset/request", json={"email": email}
        )

    async def confirm_reset(self, token: str, password: str = NEW_PASSWORD) -> Response:
        return await self.http.post(
            f"{API}/auth/password-reset/confirm",
            json={"token": token, "new_password": password},
        )

    async def password_hash(self, user_id: UUID) -> str:
        async with self.db() as db:
            return await db.scalar(
                select(UserModel.password_hash).where(UserModel.id == user_id)
            )


@pytest.fixture
async def accounts(monkeypatch, request) -> AsyncIterator[Accounts]:
    database_url = os.environ.get("TEST_RESERVATIONS_DATABASE_URL")
    if not database_url:
        pytest.skip("Defina TEST_RESERVATIONS_DATABASE_URL com um PostgreSQL isolado.")
    url = make_url(database_url)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.database
        or not url.database.endswith("_test")
    ):
        pytest.fail("Use postgresql+psycopg e um banco isolado com sufixo _test.")

    schema = f"account_email_{uuid7().hex}"
    admin_engine = create_async_engine(url)
    test_engine = create_async_engine(
        url,
        connect_args={"options": f"-csearch_path={schema}", "application_name": schema},
        pool_size=getattr(request, "param", 5),
        max_overflow=0,
        pool_timeout=2,
    )
    db_factory = async_sessionmaker(
        test_engine, autoflush=False, expire_on_commit=False
    )
    jwt = JWTService("cinema-account-email-test-secret-0000", 5, "HS256")
    mailbox = Mailbox()

    async def get_test_db() -> AsyncIterator[AsyncSession]:
        async with db_factory() as db:
            yield db

    monkeypatch.setattr(dependencies, "AsyncSessionLocal", db_factory)
    monkeypatch.setitem(app.dependency_overrides, get_db, get_test_db)
    monkeypatch.setitem(app.dependency_overrides, get_jwt_service, lambda: jwt)
    monkeypatch.setitem(app.dependency_overrides, get_email_delivery, lambda: mailbox)
    try:
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield Accounts(client, db_factory, jwt, mailbox, schema)
    finally:
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_reset_is_generic_and_persists_only_token_digest(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    unknown = await accounts.request_reset("ausente@example.com")
    known = await accounts.request_reset()
    assert unknown.status_code == known.status_code == 202
    assert unknown.content == known.content
    assert len(accounts.mailbox.messages) == 1

    token = accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")
    async with accounts.db() as db:
        stored = (await db.scalars(select(EmailTokenModel))).one()
        assert stored.digest == sha256(token.encode()).hexdigest()
        assert stored.user_id == user_id
        now = datetime.now(UTC)
        assert (
            now + timedelta(minutes=14)
            < stored.expires_at
            <= now + timedelta(minutes=15)
        )

    assert (await accounts.confirm_reset(token)).status_code == 204
    assert PasswordHasher().verify(NEW_PASSWORD, await accounts.password_hash(user_id))
    assert (await accounts.confirm_reset(token)).status_code == 400


@pytest.mark.asyncio
async def test_reset_rejects_an_expired_token_without_changing_password(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    assert (await accounts.request_reset()).status_code == 202
    token = accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")
    async with accounts.db.begin() as db:
        await db.execute(
            update(EmailTokenModel).values(
                expires_at=datetime.now(UTC) - timedelta(seconds=1)
            )
        )

    assert (await accounts.confirm_reset(token)).status_code == 400
    assert PasswordHasher().verify(
        CURRENT_PASSWORD, await accounts.password_hash(user_id)
    )


@pytest.mark.asyncio
async def test_only_one_concurrent_request_consumes_the_reset_token(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    issued = await asyncio.gather(accounts.request_reset(), accounts.request_reset())
    assert [response.status_code for response in issued] == [202, 202]
    assert len(accounts.mailbox.messages) == 1
    token = accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")

    passwords = [NEW_PASSWORD, "Outra senha segura"]
    async with asyncio.TaskGroup() as contenders, accounts.db.begin() as blocker:
        await blocker.scalar(
            select(UserModel.id).where(UserModel.id == user_id).with_for_update()
        )
        requests = [
            contenders.create_task(accounts.confirm_reset(token, password))
            for password in passwords
        ]
        async with asyncio.timeout(10):
            while True:
                await blocker.execute(text("SELECT pg_stat_clear_snapshot()"))
                waiting = await blocker.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE application_name = :name AND wait_event_type = 'Lock' "
                        "AND query LIKE '%FOR UPDATE%'"
                    ),
                    {"name": accounts.application_name},
                )
                if waiting == len(requests):
                    break
                await asyncio.sleep(0.01)
    responses = [request.result() for request in requests]
    statuses = [response.status_code for response in responses]
    assert sorted(statuses) == [204, 400]
    assert PasswordHasher().verify(
        passwords[statuses.index(204)], await accounts.password_hash(user_id)
    )
    async with accounts.db() as db:
        assert await db.scalar(select(EmailTokenModel.digest)) is None


@pytest.mark.asyncio
async def test_registration_requires_email_and_returns_generic_response(
    accounts: Accounts,
) -> None:
    await accounts.create_account()
    fresh_email = "cadastro@example.com"
    new_request, duplicate = await asyncio.gather(
        accounts.http.post(f"{API}/users", json={"email": fresh_email}),
        accounts.http.post(f"{API}/users", json={"email": ACCOUNT_EMAIL}),
    )
    assert new_request.status_code == duplicate.status_code == 202
    assert new_request.content == duplicate.content
    assert [(email, purpose) for email, purpose, _ in accounts.mailbox.messages] == [
        (fresh_email, "registration")
    ]
    async with accounts.db() as db:
        assert (
            await db.scalar(select(UserModel.id).where(UserModel.email == fresh_email))
            is None
        )

    token = accounts.mailbox.token(fresh_email, "registration")
    confirmation = {"token": token, "name": "Nova Pessoa", "password": NEW_PASSWORD}
    assert (
        await accounts.http.post(f"{API}/users/confirm", json=confirmation)
    ).status_code == 204
    assert (
        await accounts.http.post(f"{API}/users/confirm", json=confirmation)
    ).status_code == 400
    async with accounts.db() as db:
        user = await db.scalar(select(UserModel).where(UserModel.email == fresh_email))
        assert user is not None
        assert user.recovery_disabled is False
    assert (await accounts.request_reset(fresh_email)).status_code == 202
    assert accounts.mailbox.token(fresh_email, "password_reset")


@pytest.mark.asyncio
async def test_legacy_account_requires_authenticated_verification_before_reset(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account(verified=False)
    assert (await accounts.request_reset()).status_code == 202
    assert not accounts.mailbox.messages
    auth = accounts.auth(user_id)
    request_path = f"{API}/auth/email-verification/request"
    wrong_password = await accounts.http.post(
        request_path, headers=auth, json={"current_password": "Senha incorreta"}
    )
    assert wrong_password.status_code == 400
    assert not accounts.mailbox.messages

    verification = await accounts.http.post(
        request_path, headers=auth, json={"current_password": CURRENT_PASSWORD}
    )
    assert verification.status_code == 202
    token = accounts.mailbox.token(ACCOUNT_EMAIL, "email_verification")
    confirmed = await accounts.http.post(
        f"{API}/auth/email-verification/confirm", headers=auth, json={"token": token}
    )
    assert confirmed.status_code == 204
    assert (await accounts.request_reset()).status_code == 202
    assert accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")


@pytest.mark.asyncio
@pytest.mark.parametrize("accounts", [1], indirect=True)
async def test_authenticated_password_change_requires_current_password(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    path = f"{API}/users/change_password/{user_id}"
    auth = accounts.auth(user_id)
    payload = {
        "email": ACCOUNT_EMAIL,
        "new_password": NEW_PASSWORD,
        "new_password_confirmation": NEW_PASSWORD,
    }
    assert (
        await accounts.http.put(path, headers=auth, json=payload)
    ).status_code == 422
    wrong = dict(payload, current_password="Senha incorreta")
    assert (await accounts.http.put(path, headers=auth, json=wrong)).status_code == 400

    assert (await accounts.request_reset()).status_code == 202
    token = accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")
    correct = dict(payload, current_password=CURRENT_PASSWORD)
    assert (
        await accounts.http.put(path, headers=auth, json=correct)
    ).status_code == 200
    assert (await accounts.confirm_reset(token)).status_code == 400
    assert PasswordHasher().verify(NEW_PASSWORD, await accounts.password_hash(user_id))


@pytest.mark.asyncio
async def test_admin_email_update_revokes_previous_recovery_tokens(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    assert (await accounts.request_reset()).status_code == 202
    original_token = accounts.mailbox.token(ACCOUNT_EMAIL, "password_reset")

    async with accounts.db() as db:
        await UpdateUser(SQLAlchemyUserRepository(db)).execute(
            user_id, email="alterado@example.com"
        )

    assert (await accounts.confirm_reset(original_token)).status_code == 400
    assert (await accounts.request_reset("alterado@example.com")).status_code == 202
    assert (await accounts.request_reset(ACCOUNT_EMAIL)).status_code == 202
    assert len(accounts.mailbox.messages) == 1
    assert PasswordHasher().verify(
        CURRENT_PASSWORD, await accounts.password_hash(user_id)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("accounts", [1], indirect=True)
async def test_reauthentication_uses_the_login_account_limit(
    accounts: Accounts,
) -> None:
    user_id = await accounts.create_account()
    for _ in range(5):
        response = await accounts.http.post(
            f"{API}/auth/email-verification/request",
            headers=accounts.auth(user_id),
            json={"current_password": "Senha incorreta"},
        )
        assert response.status_code == 400

    blocked_login = await accounts.http.post(
        f"{API}/auth/login", json={"email": ACCOUNT_EMAIL, "password": CURRENT_PASSWORD}
    )
    assert blocked_login.status_code == 429
    assert int(blocked_login.headers["Retry-After"]) > 0
