import asyncio
import logging

from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.session import SessionFactory
from app.models.user import User, UserRole
from app.repositories.users import UserRepository
from app.security.passwords import hash_password

logger = logging.getLogger(__name__)


async def create_admin_account_if_needed() -> None:
    """
    Creates the initial administrator account if bootstrap is enabled
    and the account does not already exist.
    """

    if not settings.create_admin_account_on_startup:
        logger.info("Admin account bootstrap is disabled")
        return

    if not settings.admin_account_login or not settings.admin_account_password:
        raise RuntimeError(
            "Admin account bootstrap is enabled, but login or password is not configured"
        )

    async with SessionFactory() as session:
        users = UserRepository(session)

        existing_user = await users.get_by_email(settings.admin_account_login)

        if existing_user:
            if existing_user.role != UserRole.ADMIN:
                raise RuntimeError(
                    "Configured admin account already exists but does not have ADMIN role"
                )

            logger.info("Admin account already exists")
            return

        admin = User(
            email=settings.admin_account_login,
            password_hash=await asyncio.to_thread(hash_password, settings.admin_account_password),
            first_name="PyShop",
            last_name="Administrator",
            role=UserRole.ADMIN,
        )

        users.add(admin)

        try:
            await session.commit()
        except IntegrityError as error:
            await session.rollback()
            raise RuntimeError("Failed to create admin account") from error

        logger.info("Admin account successfully created")
