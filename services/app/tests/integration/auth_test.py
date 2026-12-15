from datetime import timedelta
from uuid import UUID

import jwt
import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from app.api.v1.dependencies import require_roles
from app.core.config import settings
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.security.tokens import hash_refresh_token, utc_now


def registration_payload(**overrides: str) -> dict[str, str]:
    payload = {
        "email": "ivanov@mail.ru",
        "password": "password123",
        "first_name": "Ivan",
        "last_name": "Ivanov",
    }
    payload.update(overrides)
    return payload


def register(client, **overrides: str) -> dict[str, object]:
    response = client.post("/api/v1/auth/register", json=registration_payload(**overrides))
    assert response.status_code == 201
    return response.json()


async def get_refresh_tokens(session_factory) -> list[RefreshToken]:
    async with session_factory() as session:
        result = await session.execute(select(RefreshToken))
        return list(result.scalars())


def test_register_creates_safe_regular_user(client) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json=registration_payload(role="admin"),
    )

    assert response.status_code == 422

    user = register(client)
    assert user["role"] == "user"
    assert "password" not in user
    assert "password_hash" not in user


def test_register_rejects_duplicate_invalid_email_and_short_password(client) -> None:
    register(client)
    assert client.post("/api/v1/auth/register", json=registration_payload()).status_code == 409
    assert (
        client.post(
            "/api/v1/auth/register", json=registration_payload(email="not-an-email")
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/auth/register", json=registration_payload(password="short")
        ).status_code
        == 422
    )


@pytest.mark.asyncio
async def test_login_stores_only_refresh_token_hash(client, session_factory) -> None:
    register(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    )

    assert response.status_code == 200
    tokens = response.json()
    stored = await get_refresh_tokens(session_factory)
    assert len(stored) == 1
    assert stored[0].token_hash == hash_refresh_token(tokens["refresh_token"])
    assert stored[0].token_hash != tokens["refresh_token"]


def test_login_does_not_disclose_invalid_credentials(client) -> None:
    register(client)
    bad_password = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password333"},
    )
    unknown_email = client.post(
        "/api/v1/auth/login",
        json={"email": "wrong@mail.ru", "password": "password333"},
    )

    assert bad_password.status_code == unknown_email.status_code == 401
    assert bad_password.json() == unknown_email.json()


@pytest.mark.asyncio
async def test_login_rejects_inactive_user(client, session_factory) -> None:
    register(client)
    async with session_factory() as session:
        await session.execute(
            update(User).where(User.email == "ivanov@mail.ru").values(is_active=False)
        )
        await session.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    )
    assert response.status_code == 401


def test_refresh_rotates_and_rejects_reuse(client) -> None:
    register(client)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    ).json()

    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["refresh_token"] != login["refresh_token"]
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
        ).status_code
        == 401
    )
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": "unknown"}).status_code == 401


@pytest.mark.asyncio
async def test_expired_refresh_token_is_rejected(client, session_factory) -> None:
    user = register(client)
    raw_token = "expired-refresh-token"
    async with session_factory() as session:
        session.add(
            RefreshToken(
                user_id=UUID(user["id"]),
                token_hash=hash_refresh_token(raw_token),
                expires_at=utc_now() - timedelta(seconds=1),
            )
        )
        await session.commit()

    assert client.post("/api/v1/auth/refresh", json={"refresh_token": raw_token}).status_code == 401


def test_change_password_revokes_refresh_tokens_and_replaces_login_password(client) -> None:
    register(client)
    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    ).json()
    change = client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {old_login['access_token']}"},
        json={
            "current_password": "password123",
            "new_password": "password12345",
        },
    )

    assert change.status_code == 204
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": old_login["refresh_token"]}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "ivanov@mail.ru", "password": "password123"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "ivanov@mail.ru", "password": "password12345"},
        ).status_code
        == 200
    )


def test_change_password_rejects_bad_current_or_new_password(client) -> None:
    register(client)
    tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    ).json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=headers,
            json={"current_password": "password777", "new_password": "password12345"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=headers,
            json={"current_password": "password123", "new_password": "pass"},
        ).status_code
        == 422
    )


def test_logout_is_idempotent_and_revokes_refresh_token(client) -> None:
    register(client)
    tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    ).json()

    assert (
        client.post(
            "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        ).status_code
        == 401
    )


def test_current_user_validates_access_token(client) -> None:
    registered = register(client)
    tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "ivanov@mail.ru", "password": "password123"},
    ).json()

    success = client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert success.status_code == 200
    assert success.json()["id"] == registered["id"]
    assert client.get("/api/v1/users/me").status_code == 401
    assert (
        client.get("/api/v1/users/me", headers={"Authorization": "Bearer invalid"}).status_code
        == 401
    )
    expired = jwt.encode(
        {
            "sub": registered["id"],
            "iat": utc_now() - timedelta(minutes=2),
            "exp": utc_now() - timedelta(minutes=1),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (
        client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )


def test_openapi_uses_http_bearer_authentication() -> None:
    from app.main import app

    scheme = app.openapi()["components"]["securitySchemes"]["BearerAuth"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    assert scheme["bearerFormat"] == "JWT"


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
