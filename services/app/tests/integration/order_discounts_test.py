import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.order import Order
from app.models.order_promotion import GrantSource, PromotionType, UserPromotionGrant
from app.models.product import Product
from app.models.user import User
from app.schemas.auth import RegisterRequest
from app.schemas.order_promotions import OrderPromotionCreate
from app.schemas.orders import OrderCreate
from app.security.tokens import utc_now
from app.services.auth import AuthService
from app.services.cart import CartError
from app.services.order_promotions import OrderPromotionService
from app.services.orders import OrderService


def campaign(kind=PromotionType.PERSONAL):
    return OrderPromotionCreate(
        type=kind,
        name="Sale",
        discount_percent="10.00",
        is_active=True,
        starts_at=utc_now() - timedelta(days=1),
        ends_at=utc_now() + timedelta(days=1),
    )


def contact():
    return OrderCreate(
        contact_name="Ivan Ivanov",
        contact_email="ivanov@mail.ru",
        contact_phone="+79991234567",
        delivery_address="Moscow",
    )


async def setup_cart(factory):
    async with factory() as session:
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        mouse = Product(
            name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100"), stock_quantity=5
        )
        cart = Cart(user=user, items=[CartItem(product=mouse, quantity=1)])
        session.add(cart)
        service = OrderPromotionService(session)
        promotion = await service.create(campaign())
        await service.assign(promotion.id, [user.id], user.id)
        return user.id, promotion.id


async def test_unique_assignment_and_revocation(session_factory):
    user_id, promotion_id = await setup_cart(session_factory)
    async with session_factory() as session:
        session.add(
            UserPromotionGrant(user_id=user_id, promotion_id=promotion_id, source=GrantSource.ADMIN)
        )
        with pytest.raises(IntegrityError, match="uq_user_promotion_grants_promotion_id"):
            await session.commit()
        await session.rollback()
        service = OrderPromotionService(session)
        await service.revoke(promotion_id, user_id)
        result = await service.assign(promotion_id, [user_id], user_id)
        assert result.existing == 1 and result.assigned == 0
        grant = (await session.scalars(select(UserPromotionGrant))).one()
        assert grant.revoked_at and grant.used_at is None
        order = await OrderService(session).checkout(user_id, None, contact())
        assert order.total_amount == Decimal("100")


async def test_checkout_rollback_keeps_grant_available(session_factory):
    user_id, promotion_id = await setup_cart(session_factory)
    async with session_factory() as session:
        await session.execute(
            text(
                "ALTER TABLE user_promotion_grants "
                "ADD CONSTRAINT reject_use CHECK (used_at IS NULL)"
            )
        )
        await session.commit()
        with pytest.raises(IntegrityError, match="reject_use"):
            await OrderService(session).checkout(user_id, None, contact())
        assert await session.scalar(select(Order.id)) is None
        assert await session.scalar(select(Cart.status)) == CartStatus.ACTIVE
        assert await session.scalar(select(CartItem.quantity)) == 1
        assert await session.scalar(select(Product.stock_quantity)) == 5
        grant = (await session.scalars(select(UserPromotionGrant))).one()
        assert (
            grant.promotion_id == promotion_id and grant.used_at is None and grant.order_id is None
        )


async def test_concurrent_checkout_uses_one_grant(committed_sessions):
    user_id, promotion_id = await setup_cart(committed_sessions)
    barrier = asyncio.Barrier(2)

    async def checkout():
        async with committed_sessions() as session:
            await session.connection()
            await barrier.wait()
            try:
                return await OrderService(session).checkout(user_id, None, contact())
            except CartError as exc:
                assert exc.status == 404
                return None

    results = await asyncio.wait_for(asyncio.gather(checkout(), checkout()), timeout=15)
    assert results.count(None) == 1
    async with committed_sessions() as session:
        order = (await session.scalars(select(Order))).one()
        grant = (await session.scalars(select(UserPromotionGrant))).one()
        assert order.order_promotion_id == promotion_id and order.total_amount == Decimal("90")
        assert grant.used_at and grant.order_id == order.id


async def test_registration_and_welcome_are_atomic(session_factory):
    async with session_factory() as session:
        await OrderPromotionService(session).create(campaign(PromotionType.WELCOME))
        await session.execute(
            text("ALTER TABLE user_promotion_grants ADD CONSTRAINT reject_grant CHECK (false)")
        )
        await session.commit()
        payload = RegisterRequest(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password="password123"
        )
        with pytest.raises(IntegrityError, match="reject_grant"):
            await AuthService(session).register(payload)
        assert await session.scalar(select(User.id)) is None


async def test_backfill_existing_order(test_database_url):
    engine = create_async_engine(test_database_url)
    schema = f"backfill_{uuid4().hex}"

    def upgrade(connection, revision):
        config = Config("alembic.ini")
        config.attributes.update(connection=connection, configure_logger=False)
        command.upgrade(config, revision)

    try:
        # DDL and the legacy order are rolled back when this connection closes.
        async with engine.connect() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            await connection.run_sync(upgrade, "0002")
            await connection.execute(
                text(
                    "INSERT INTO orders (id,status,total_amount,contact_name,"
                    "contact_email,contact_phone,delivery_address) "
                    "VALUES (gen_random_uuid(),'pending',100.50,'Ivan Ivanov',"
                    "'ivanov@mail.ru','+79991234567','Moscow')"
                )
            )
            await connection.run_sync(upgrade, "head")
            row = (
                await connection.execute(
                    text(
                        "SELECT subtotal_amount, discount_amount, total_amount, "
                        "order_promotion_id, "
                        "promotion_name_snapshot, promotion_code_snapshot, "
                        "discount_percent_snapshot FROM orders"
                    )
                )
            ).one()
            assert tuple(row) == (
                Decimal("100.50"),
                Decimal("0"),
                Decimal("100.50"),
                None,
                None,
                None,
                None,
            )
    finally:
        await engine.dispose()


async def test_scheduled_welcome_is_only_granted_once(session_factory, monkeypatch):
    async with session_factory() as session:
        service = OrderPromotionService(session)
        scheduled = campaign(PromotionType.WELCOME)
        scheduled.starts_at = utc_now() + timedelta(hours=1)
        first = await service.create(scheduled)
        user = await AuthService(session).register(
            RegisterRequest(
                email="ivanov@mail.ru",
                first_name="Ivan",
                last_name="Ivanov",
                password="password123",
            )
        )
        better = campaign(PromotionType.WELCOME)
        better.discount_percent = Decimal("20")
        await service.create(better)
        await service.repo.welcome(user.id, utc_now())
        await session.commit()
        grants = await service.mine(user.id)
        assert len(grants) == 1
        assert grants[0].promotion_id == first.id
        assert not grants[0].is_available
        assert await service.for_checkout(user.id, None) == (None, None)

        monkeypatch.setattr("app.services.order_promotions.utc_now", lambda: first.starts_at)
        assert (await service.mine(user.id))[0].is_available
        promotion, grant = await service.for_checkout(user.id, None)
        assert promotion.id == grant.promotion_id == first.id

        monkeypatch.setattr("app.services.order_promotions.utc_now", lambda: first.ends_at)
        assert not (await service.mine(user.id))[0].is_available
        assert await service.for_checkout(user.id, None) == (None, None)
