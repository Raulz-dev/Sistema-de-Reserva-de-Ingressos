import asyncio
import os
from collections.abc import AsyncIterator
from uuid import uuid7

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.config.settings import settings
from app.database.session import get_db
from app.main import app
from app.security.password import PasswordHasher
from app.users.infrastructure.login_throttle import (
    ACCOUNT_LIMIT,
    IP_LIMIT,
    WINDOW,
    PostgreSQLLoginThrottle,
    login_attempts,
)
from app.users.infrastructure.models import UserModel

LOGIN_URL = "/api/v1/auth/login"


@pytest.fixture
async def database() -> AsyncIterator[async_sessionmaker]:
    database_url = os.environ.get("TEST_RESERVATIONS_DATABASE_URL")
    if not database_url:
        pytest.skip("Defina TEST_RESERVATIONS_DATABASE_URL com um PostgreSQL isolado.")

    url = make_url(database_url)
    if url.drivername != "postgresql+psycopg" or not (url.database or "").endswith(
        "_test"
    ):
        pytest.fail("Use postgresql+psycopg e um banco isolado com sufixo _test.")

    schema = f"login_{uuid7().hex}"
    admin_engine = create_async_engine(url)
    test_engine = create_async_engine(
        url, connect_args={"options": f"-csearch_path={schema}"}
    )
    factory = async_sessionmaker(test_engine, expire_on_commit=False)

    async def test_db():
        async with factory() as db:
            yield db

    try:
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
        async with test_engine.begin() as conn:
            await conn.run_sync(UserModel.__table__.create)
            await conn.run_sync(login_attempts.create)

        app.dependency_overrides[get_db] = test_db
        yield factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await admin_engine.dispose()


def client(ip: str) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(
            app=ProxyHeadersMiddleware(app, trusted_hosts=["192.0.2.10"]),
            client=(ip, 1234),
        ),
        base_url="http://test",
    )


async def test_invalid_credentials_and_shared_account_limit(database):
    email = "pessoa@example.com"
    async with database.begin() as db:
        db.add(
            UserModel(
                name="Pessoa Teste",
                email=email,
                password_hash=PasswordHasher().hash("senha-correta"),
            )
        )

    async with client("192.0.2.1") as first, client("192.0.2.2") as second:
        wrong = await first.post(LOGIN_URL, json={"email": email, "password": "errada"})
        absent = await first.post(
            LOGIN_URL, json={"email": "ausente@example.com", "password": "errada"}
        )
        assert wrong.status_code == absent.status_code == 401
        assert wrong.json() == absent.json()
        assert wrong.headers["WWW-Authenticate"] == absent.headers["WWW-Authenticate"]

        requests = [
            current.post(LOGIN_URL, json={"email": email, "password": "errada"})
            for current in (first, second) * ACCOUNT_LIMIT
        ]
        responses = await asyncio.gather(*requests)
        assert (
            sum(response.status_code == 401 for response in responses)
            == ACCOUNT_LIMIT - 1
        )
        blocked = [response for response in responses if response.status_code == 429]
        assert len(blocked) == ACCOUNT_LIMIT + 1
        assert all(
            1 <= int(response.headers["Retry-After"]) <= WINDOW.total_seconds()
            for response in blocked
        )

        async with database.begin() as db:
            await db.execute(update(login_attempts).values(expires_at=text("now()")))
        valid = await second.post(
            LOGIN_URL, json={"email": email, "password": "senha-correta"}
        )
        assert valid.status_code == 200
        assert valid.json()["token_type"] == "bearer"
        assert valid.json()["access_token"]


async def test_ip_limit_ignores_forwarding_header(database, monkeypatch):
    monkeypatch.setattr(PasswordHasher, "verify", lambda *_: False)
    async with client("192.0.2.1") as first, client("192.0.2.2") as second:
        for index in range(IP_LIMIT):
            response = await first.post(
                LOGIN_URL,
                json={"email": f"pessoa{index}@example.com", "password": "errada"},
                headers={"X-Forwarded-For": f"198.51.100.{index}"},
            )
            assert response.status_code == 401

        data = {"email": "outra@example.com", "password": "errada"}
        blocked = await first.post(
            LOGIN_URL, json=data, headers={"X-Forwarded-For": "198.51.100.254"}
        )
        assert blocked.status_code == 429
        assert 1 <= int(blocked.headers["Retry-After"]) <= WINDOW.total_seconds()
        independent = await second.post(LOGIN_URL, json=data)
        assert independent.status_code == 401


async def test_trusted_proxy_preserves_client_ip_limit(database):
    async with database() as db:
        throttle = PostgreSQLLoginThrottle(db, settings.jwt_secret)
        for index in range(IP_LIMIT):
            assert (
                await throttle.retry_after(
                    "198.51.100.10", f"pessoa{index}@example.com"
                )
                is None
            )

    async with client("192.0.2.10") as proxy:
        data = {"email": "pessoa@example.com", "password": "errada"}
        blocked = await proxy.post(
            LOGIN_URL, json=data, headers={"X-Forwarded-For": "198.51.100.10"}
        )
        independent = await proxy.post(
            LOGIN_URL, json=data, headers={"X-Forwarded-For": "198.51.100.11"}
        )
        assert blocked.status_code == 429
        assert independent.status_code == 401
