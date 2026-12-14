# ruff: noqa: E402

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

test_db_path = Path("/tmp/py-online-shop-reviews-tests.db")

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{test_db_path}"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-auth-tests"

import app.models  # noqa: F401
from app.db.base import Base
from app.db.session import get_db
from app.main import app

test_engine = create_async_engine(os.environ["DATABASE_URL"])

TestSessionFactory = async_sessionmaker(
    test_engine,
    expire_on_commit=False,
)


async def override_get_db() -> AsyncGenerator[AsyncSession]:
    async with TestSessionFactory() as session:
        yield session


app.dependency_overrides[get_db] = override_get_db


@pytest_asyncio.fixture(autouse=True)
async def database() -> AsyncGenerator[None]:
    """Create a clean database for every test."""
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    yield

    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def session_factory():
    return TestSessionFactory
