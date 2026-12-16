import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

os.environ["DATABASE_URL"] = "postgresql+asyncpg://unused@127.0.0.1:1/unused"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-auth-tests"
os.environ["CREATE_ADMIN_ACCOUNT_ON_STARTUP"] = "false"


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    # Only tests that request a database need Docker.
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(
        "postgres:17-alpine",
        username="py_online_shop_test",
        password="test_password",
        dbname="py_online_shop_test",
        driver="asyncpg",
    ) as postgres:
        yield postgres.get_connection_url()


def migrate(connection: Connection, *, check: bool) -> None:
    root = Path(__file__).resolve().parents[3]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "services/app/src/app/migrations"))
    config.attributes.update(connection=connection, configure_logger=False)
    command.upgrade(config, "head")
    if check:
        command.check(config)


@asynccontextmanager
async def migrated_schema(url: str, *, check: bool = False) -> AsyncIterator[AsyncEngine]:
    schema = f"pytest_{uuid4().hex}"
    admin = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin.begin() as connection:
            identity = await connection.execute(text("SELECT current_database(), session_user"))
            if tuple(identity.one()) != ("py_online_shop_test", "py_online_shop_test"):
                pytest.fail("PostgreSQL connection did not reach the dedicated test database")
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        try:
            engine = create_async_engine(
                url, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}}
            )
            try:
                async with engine.begin() as connection:
                    await connection.run_sync(lambda conn: migrate(conn, check=check))
                yield engine
            finally:
                await engine.dispose()
        finally:
            async with admin.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    finally:
        await admin.dispose()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def db_engine(test_database_url):
    # NullPool keeps asyncpg connections on the loop that opened them.
    async with migrated_schema(test_database_url, check=True) as engine:
        yield engine


@pytest_asyncio.fixture
async def session_factory(db_engine):
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        try:
            yield async_sessionmaker(
                connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
        finally:
            await transaction.rollback()


@pytest_asyncio.fixture
async def committed_sessions(test_database_url):
    async with migrated_schema(test_database_url) as engine:
        yield async_sessionmaker(engine, expire_on_commit=False)
