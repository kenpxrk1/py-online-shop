import pytest
from fastapi import HTTPException

from app.api.v1.dependencies import require_roles
from app.models.user import User, UserRole


@pytest.mark.asyncio
async def test_role_dependency_rejects_user_and_allows_admin() -> None:
    checker = require_roles(UserRole.ADMIN)
    user = User(email="ivanov@mail.ru", password_hash="hash", first_name="Ivan", last_name="Ivanov")
    with pytest.raises(HTTPException) as error:
        await checker(user)
    assert error.value.status_code == 403

    admin = User(
        email="pupkin@mail.ru",
        password_hash="hash",
        first_name="Vasya",
        last_name="Pupkin",
        role=UserRole.ADMIN,
    )
    assert await checker(admin) is admin
