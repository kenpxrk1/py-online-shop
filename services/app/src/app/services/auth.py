import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.repositories.order_promotions import OrderPromotionRepository
from app.repositories.refresh_tokens import RefreshTokenRepository
from app.repositories.users import UserRepository
from app.schemas.auth import RegisterRequest, TokenPair
from app.security.passwords import hash_password, verify_password
from app.security.tokens import (
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
    utc_now,
)


class EmailAlreadyRegisteredError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class InvalidRefreshTokenError(Exception):
    pass


def _is_expired(value: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value <= utc_now()


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.refresh_tokens = RefreshTokenRepository(session)

    async def register(self, payload: RegisterRequest) -> User:
        if await self.users.get_by_email(payload.email):
            await self.session.rollback()
            raise EmailAlreadyRegisteredError

        user = User(
            email=payload.email,
            password_hash=await asyncio.to_thread(hash_password, payload.password),
            first_name=payload.first_name,
            last_name=payload.last_name,
            role=UserRole.USER,
        )
        self.users.add(user)
        try:
            await self.session.flush()
        except IntegrityError as error:
            await self.session.rollback()
            raise EmailAlreadyRegisteredError from error
        try:
            await OrderPromotionRepository(self.session).welcome(user.id, utc_now())
            await self.session.commit()
        except SQLAlchemyError:
            await self.session.rollback()
            raise
        await self.session.refresh(user)
        return user

    async def login(self, email: str, password: str) -> TokenPair:
        user = await self.users.get_by_email(email)
        if (
            not user
            or not user.is_active
            or not await asyncio.to_thread(verify_password, password, user.password_hash)
        ):
            await self.session.rollback()
            raise InvalidCredentialsError
        return await self._issue_and_persist_token_pair(user)

    async def refresh(self, raw_refresh_token: str) -> TokenPair:
        token = await self.refresh_tokens.get_by_hash_for_update(
            hash_refresh_token(raw_refresh_token)
        )
        if (
            token is None
            or token.revoked_at is not None
            or _is_expired(token.expires_at)
            or not token.user.is_active
        ):
            await self.session.rollback()
            raise InvalidRefreshTokenError

        token.revoked_at = utc_now()
        return await self._issue_and_persist_token_pair(token.user)

    async def change_password(
        self,
        user: User,
        current_password: str,
        new_password: str,
    ) -> None:
        if not await asyncio.to_thread(verify_password, current_password, user.password_hash):
            await self.session.rollback()
            raise InvalidCredentialsError

        now = utc_now()
        user.password_hash = await asyncio.to_thread(hash_password, new_password)
        await self.refresh_tokens.revoke_active_for_user(user.id, now)
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def logout(self, raw_refresh_token: str) -> None:
        token = await self.refresh_tokens.get_by_hash_for_update(
            hash_refresh_token(raw_refresh_token)
        )
        if token is not None and token.revoked_at is None:
            token.revoked_at = utc_now()
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def _issue_and_persist_token_pair(self, user: User) -> TokenPair:
        refresh_token = create_refresh_token()
        expires_at = utc_now() + timedelta(days=settings.refresh_token_expire_days)
        self.refresh_tokens.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_refresh_token(refresh_token),
                expires_at=expires_at,
            )
        )
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return TokenPair(
            access_token=create_access_token(str(user.id)),
            refresh_token=refresh_token,
        )
