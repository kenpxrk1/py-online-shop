import jwt
import pytest

from app.security.passwords import hash_password, verify_password
from app.security.tokens import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_refresh_token,
)


def test_password_hash_is_not_password_and_verifies() -> None:
    password = "password123"
    password_hash = hash_password(password)

    assert password_hash != password
    assert verify_password(password, password_hash)
    assert not verify_password("password333", password_hash)


def test_access_token_has_required_claims_and_rejects_tampering() -> None:
    token = create_access_token("user-id")
    claims = decode_access_token(token)

    assert claims["sub"] == "user-id"
    assert {"iat", "exp", "jti"}.issubset(claims)
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(f"{token}corrupted")


def test_refresh_tokens_are_random_and_hash_deterministically() -> None:
    first = create_refresh_token()
    second = create_refresh_token()

    assert first != second
    assert hash_refresh_token(first) == hash_refresh_token(first)
    assert hash_refresh_token(first) != hash_refresh_token(second)


def test_empty_jwt_secret_generates_a_per_startup_key():
    from app.core.config import Settings

    first = Settings(jwt_secret_key="")
    second = Settings(jwt_secret_key="")
    assert len(first.jwt_secret_key) >= 32
    assert first.jwt_secret_key != second.jwt_secret_key
    assert Settings(jwt_secret_key=first.jwt_secret_key).jwt_secret_key == first.jwt_secret_key
