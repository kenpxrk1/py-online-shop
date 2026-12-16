import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.models.user import User, UserRole
from app.security.passwords import verify_password
from app.util import admin_bootstrap

ADMIN_EMAIL = "ivanov@mail.ru"
ADMIN_PASSWORD = "password123"


@pytest.fixture
def admin_startup(monkeypatch, session_factory):
    monkeypatch.setattr(admin_bootstrap, "SessionFactory", session_factory)
    monkeypatch.setattr(admin_bootstrap.settings, "create_admin_account_on_startup", True)
    monkeypatch.setattr(admin_bootstrap.settings, "admin_account_login", ADMIN_EMAIL)
    monkeypatch.setattr(admin_bootstrap.settings, "admin_account_password", ADMIN_PASSWORD)


async def test_startup_creates_admin_once(admin_startup, session_factory):
    async with app.router.lifespan_context(app):
        async with session_factory() as session:
            admin = (await session.scalars(select(User))).one()
            assert admin.email == ADMIN_EMAIL
            assert admin.role is UserRole.ADMIN
            assert admin.is_active
            assert admin.password_hash != ADMIN_PASSWORD
            assert verify_password(ADMIN_PASSWORD, admin.password_hash)
            admin_id, original_hash = admin.id, admin.password_hash

    async with app.router.lifespan_context(app):
        async with session_factory() as session:
            admin = (await session.scalars(select(User))).one()
            assert (admin.id, admin.password_hash) == (admin_id, original_hash)


async def test_startup_skips_admin_when_disabled(admin_startup, monkeypatch, session_factory):
    monkeypatch.setattr(admin_bootstrap.settings, "create_admin_account_on_startup", False)
    async with app.router.lifespan_context(app):
        async with session_factory() as session:
            assert await session.scalar(select(User.id)) is None


@pytest.mark.parametrize("setting", ["admin_account_login", "admin_account_password"])
async def test_startup_rejects_missing_admin_credentials(admin_startup, monkeypatch, setting):
    monkeypatch.setattr(admin_bootstrap.settings, setting, None)
    with pytest.raises(RuntimeError, match="login or password is not configured"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup should have rejected the configuration")


async def test_startup_does_not_promote_existing_user(admin_startup, session_factory):
    async with session_factory() as session:
        user = User(
            email=ADMIN_EMAIL,
            first_name="Ivan",
            last_name="Ivanov",
            password_hash="existing-hash",
        )
        session.add(user)
        await session.commit()
        user_id = user.id

    with pytest.raises(RuntimeError, match="does not have ADMIN role"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup should have rejected the existing user")

    async with session_factory() as session:
        user = (await session.scalars(select(User))).one()
        assert user.id == user_id
        assert user.role is UserRole.USER
        assert user.password_hash == "existing-hash"


async def test_startup_rolls_back_rejected_admin_insert(admin_startup, session_factory):
    # The outer test transaction rolls back this constraint along with the test data.
    async with session_factory() as session:
        await session.execute(
            text("ALTER TABLE users ADD CONSTRAINT reject_admin CHECK (role <> 'ADMIN')")
        )
        await session.commit()

    with pytest.raises(RuntimeError, match="Failed to create admin account") as error:
        async with app.router.lifespan_context(app):
            pytest.fail("Startup should have failed after the rejected insert")

    assert isinstance(error.value.__cause__, IntegrityError)
    assert "reject_admin" in str(error.value.__cause__)
    async with session_factory() as session:
        assert await session.scalar(select(User.id)) is None
