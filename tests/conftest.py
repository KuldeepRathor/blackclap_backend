"""Test fixtures.

Runs against a real Postgres database named `<dev db>_test` on the same server
as DATABASE_URL (created on first run). The schema is rebuilt from the ORM
metadata once per session and every table is truncated between tests, so the
dev database is never touched.

    ENV=development pytest
"""

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config.settings import settings
from app.core.database.session import get_db
from app.core.security.password import hash_password
from app.main import app
from app.modules.admin.models import AdminUser
from app.modules.users.models import User
from app.shared.models.base import Base

DEV_URL = make_url(settings.DATABASE_URL)
TEST_URL = DEV_URL.set(database=f"{DEV_URL.database}_test")

PASSWORD = "correct-horse-battery"


async def _ensure_test_database() -> None:
    admin_engine = create_async_engine(
        DEV_URL.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    async with admin_engine.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"),
            {"n": TEST_URL.database},
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{TEST_URL.database}"'))
    await admin_engine.dispose()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    if not settings.ADMIN_JWT_SECRET_KEY:
        pytest.skip("ADMIN_JWT_SECRET_KEY is not set")
    await _ensure_test_database()
    eng = create_async_engine(TEST_URL)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture(loop_scope="session")
async def sessionmaker(
    engine: AsyncEngine,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _get_db() -> AsyncIterator[AsyncSession]:
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = _get_db
    yield maker
    app.dependency_overrides.pop(get_db, None)
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest_asyncio.fixture(loop_scope="session")
async def db(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as s:
        yield s


@pytest_asyncio.fixture(loop_scope="session")
async def client(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1"
    ) as c:
        yield c


@pytest_asyncio.fixture(loop_scope="session")
async def admin(db: AsyncSession) -> AdminUser:
    a = AdminUser(
        email="admin@blackclap.test",
        name="Test Admin",
        hashed_password=hash_password(PASSWORD),
        is_active=True,
    )
    db.add(a)
    await db.commit()
    return a


@pytest_asyncio.fixture(loop_scope="session")
async def admin_headers(client: AsyncClient, admin: AdminUser) -> dict[str, str]:
    res = await client.post(
        "/admin/auth/login", json={"email": admin.email, "password": PASSWORD}
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def make_user(db: AsyncSession, username: str | None = None) -> User:
    username = username or f"user_{uuid.uuid4().hex[:8]}"
    u = User(
        email=f"{username}@blackclap-tests.com",
        username=username,
        hashed_password=hash_password(PASSWORD),
        is_active=True,
    )
    db.add(u)
    await db.commit()
    return u


async def user_login(client: AsyncClient, user: User) -> dict[str, str]:
    """Returns {"access": ..., "refresh": ...} for an app user."""
    res = await client.post(
        "/auth/login",
        json={"email_or_username": user.username, "password": PASSWORD},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return {"access": body["access_token"], "refresh": body["refresh_token"]}
