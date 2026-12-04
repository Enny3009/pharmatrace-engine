"""
Test harness.

* Runs against a dedicated database (``pharmatrace_test`` by default, override with
  ``TEST_POSTGRES_DB``) that is dropped, recreated and migrated with ``alembic upgrade head``
  once per test session - so the suite also proves the migrations are complete.
* Uses NullPool engines and per-call Redis clients so nothing is bound to a stale event loop.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path

# Must happen before any `app.*` import: Settings are read at import time.
os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "pharmatrace_test")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-not-for-production-use-0123456789")
os.environ["RATE_LIMIT_ENABLED"] = "false"  # enabled explicitly in test_rate_limit.py
os.environ["EMAIL_BACKEND"] = "console"
os.environ["SMS_BACKEND"] = "console"
os.environ["LOG_JSON"] = "false"

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
import redis.asyncio as aioredis  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core import database as db_module  # noqa: E402
from app.core import redis as redis_module  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.redis import get_redis  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models.organization import Organization  # noqa: E402
from app.models.user import Role, User  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent

test_engine = create_async_engine(settings.SQLALCHEMY_DATABASE_URI, echo=False, poolclass=NullPool)
TestingSessionLocal = async_sessionmaker(
    bind=test_engine, class_=AsyncSession, expire_on_commit=False
)

# Code that opens sessions/clients outside FastAPI dependencies (middleware, workers,
# health checks) resolves them through these module attributes at call time.
db_module.AsyncSessionLocal = TestingSessionLocal
db_module.worker_sessionmaker = lambda: TestingSessionLocal  # type: ignore[assignment]
redis_module.get_redis_client = lambda: aioredis.from_url(settings.REDIS_URL, decode_responses=True)  # type: ignore[assignment]


async def _recreate_database() -> None:
    admin = await asyncpg.connect(
        user=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database="postgres",
    )
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{settings.POSTGRES_DB}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{settings.POSTGRES_DB}"')
    finally:
        await admin.close()


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    from alembic import command
    from alembic.config import Config

    asyncio.run(_recreate_database())
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with TestingSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with TestingSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    test_redis = aioredis.from_url(settings.REDIS_URL, decode_responses=True)

    async def override_get_redis() -> aioredis.Redis:
        return test_redis

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_redis] = override_get_redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver/api/v1") as ac:
        yield ac

    app.dependency_overrides.clear()
    await test_redis.aclose()


async def _make_user(
    session: AsyncSession, org_id: uuid.UUID, role_name: str, pwd_hash: str
) -> User:
    from app.core.permissions import DEFAULT_ROLE_PERMISSIONS, grant_permissions

    role = Role(
        id=uuid.uuid4(), organization_id=org_id, name=role_name, description=role_name.title()
    )
    session.add(role)
    await session.flush()
    await grant_permissions(session, role, DEFAULT_ROLE_PERMISSIONS[role_name])
    user = User(
        id=uuid.uuid4(),
        organization_id=org_id,
        role_id=role.id,
        email=f"{role_name.lower()}_{org_id.hex[:6]}@testpharma.com",
        password_hash=pwd_hash,
        first_name=role_name.title().replace("_", " "),
        last_name="Tester",
        is_active=True,
    )
    session.add(user)
    return user


@pytest_asyncio.fixture
async def test_auth_context() -> dict:
    """Provisions an isolated organization with users for several roles."""
    org_id = uuid.uuid4()
    password = "SecurePassword2026!"
    pwd_hash = hash_password(password)

    org = Organization(
        id=org_id,
        name=f"Test Pharma Corp {org_id.hex[:6]}",
        legal_name="Test Pharma Corporation Inc.",
        license_number=f"FDA-TST-{org_id.hex[:6]}",
        genesis_hash=f"test_genesis_{org_id.hex}",
    )

    async with TestingSessionLocal() as session:
        session.add(org)
        await session.flush()
        admin = await _make_user(session, org_id, "ADMIN", pwd_hash)
        qa = await _make_user(session, org_id, "QA_OFFICER", pwd_hash)
        warehouse = await _make_user(session, org_id, "WAREHOUSE_STAFF", pwd_hash)
        manager = await _make_user(session, org_id, "INVENTORY_MANAGER", pwd_hash)
        await session.commit()

    return {
        "organization_id": org_id,
        "password": password,
        "admin_email": admin.email,
        "admin_id": admin.id,
        "qa_email": qa.email,
        "qa_id": qa.id,
        "warehouse_email": warehouse.email,
        "warehouse_id": warehouse.id,
        "manager_email": manager.email,
        "manager_id": manager.id,
    }


async def login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    res = await client.post("/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}
