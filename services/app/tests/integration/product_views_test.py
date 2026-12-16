import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.models.product import Product
from app.models.product_view import ProductView
from app.models.product_view_event import ProductViewEvent
from app.models.user import User
from app.repositories.products import ProductRepository
from app.security.tokens import utc_now
from app.services.catalog import CatalogService


async def seed(factory):
    async with factory() as session:
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        product = Product(name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100"))
        session.add_all([user, product])
        await session.commit()
        return user.id, product.id


async def test_view_constraints(session_factory):
    user, product = await seed(session_factory)
    async with session_factory() as session:
        await ProductRepository(session).record_view(user, product)
        await session.commit()
        for uid, pid in [(user, product), (uuid4(), product), (user, uuid4())]:
            session.add(ProductView(user_id=uid, product_id=pid))
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()


async def test_concurrent_views(committed_sessions):
    ids = await seed(committed_sessions)
    barrier = asyncio.Barrier(2)

    async def record():
        async with committed_sessions.begin() as session:
            await session.connection()
            await barrier.wait()
            await ProductRepository(session).record_view(*ids)

    await asyncio.wait_for(asyncio.gather(record(), record()), timeout=15)
    async with committed_sessions() as session:
        view = (await session.scalars(select(ProductView))).one()
        events = (await session.scalars(select(ProductViewEvent))).all()
        assert len(events) == 2
        assert view.viewed_at == max(event.viewed_at for event in events)
        before = view.viewed_at
        await ProductRepository(session).record_view(*ids)
        await session.refresh(view)
        assert view.viewed_at > before


def migrate(connection, operation, *args):
    config = Config("alembic.ini")
    config.attributes.update(connection=connection, configure_logger=False)
    operation(config, *args)


async def test_migration_keeps_latest_view(committed_sessions):
    user, product = await seed(committed_sessions)
    async with committed_sessions.begin() as session:
        connection = await session.connection()
        await connection.run_sync(migrate, command.downgrade, "0003")
        now = utc_now()
        for date in (now, now - timedelta(days=1)):
            session.add(ProductView(user_id=user, product_id=product, viewed_at=date))
        await session.flush()
        await connection.run_sync(migrate, command.upgrade, "head")
        assert (await session.scalars(select(ProductView.viewed_at))).one() == now


async def test_event_migration_preserves_views(committed_sessions):
    ids = await seed(committed_sessions)
    async with committed_sessions.begin() as session:
        await ProductRepository(session).record_view(*ids)
        await session.flush()
        original = (await session.execute(select(ProductView.id, ProductView.viewed_at))).one()
        connection = await session.connection()
        await connection.run_sync(migrate, command.downgrade, "0004")
        assert await session.scalar(text("SELECT to_regclass('product_view_events')")) is None
        await connection.run_sync(migrate, command.upgrade, "head")
        await connection.run_sync(migrate, command.check)
        assert (
            await session.execute(select(ProductView.id, ProductView.viewed_at))
        ).one() == original
        assert await session.scalar(select(ProductViewEvent.id)) is None


async def test_five_views_and_another_product(session_factory, monkeypatch):
    user, product = await seed(session_factory)
    start = utc_now()
    times = [start + timedelta(minutes=i) for i in range(6)]
    monkeypatch.setattr("app.repositories.products.utc_now", iter(times).__next__)
    async with session_factory() as session:
        repo = ProductRepository(session)
        for i in range(5):
            await repo.record_view(user, product)
            await session.commit()
            view = (await session.execute(select(ProductView.id, ProductView.viewed_at))).one()
            if i == 0:
                first_id = view.id
            assert view.id == first_id and view.viewed_at == times[i]
            events = await session.scalars(
                select(ProductViewEvent).order_by(ProductViewEvent.viewed_at)
            )
            assert [(e.user_id, e.product_id, e.viewed_at) for e in events] == [
                (user, product, time) for time in times[: i + 1]
            ]
        other = Product(name="Apple Keyboard", slug="apple-keyboard", price=Decimal("200"))
        session.add(other)
        await session.flush()
        await repo.record_view(user, other.id)
        await session.commit()
        assert set(await session.scalars(select(ProductView.product_id))) == {product, other.id}
        assert list(
            await session.scalars(
                select(ProductViewEvent.product_id).order_by(ProductViewEvent.viewed_at)
            )
        ) == [product] * 5 + [other.id]


async def test_event_foreign_keys(session_factory):
    user, product = await seed(session_factory)
    async with session_factory() as session:
        for uid, pid in [(uuid4(), product), (user, uuid4())]:
            session.add(ProductViewEvent(user_id=uid, product_id=pid))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()
        session.add(ProductViewEvent(user_id=user, product_id=product))
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(delete(Product).where(Product.id == product))
        await session.rollback()
        await session.execute(delete(User).where(User.id == user))
        assert await session.scalar(select(ProductViewEvent.id)) is None


@pytest.mark.parametrize("existing", [False, True])
async def test_failed_event_rolls_back_view(session_factory, existing):
    user, product = await seed(session_factory)
    async with session_factory() as session:
        service = CatalogService(session)
        if existing:
            await service.get_product(product, user)
        before = await session.scalar(select(ProductView.viewed_at))
        await session.execute(
            text(
                "ALTER TABLE product_view_events ADD CONSTRAINT reject_event CHECK(false) NOT VALID"
            )
        )
        await session.commit()
        with pytest.raises(IntegrityError, match="reject_event"):
            await service.get_product(product, user)
        assert await session.scalar(select(ProductView.viewed_at)) == before
        events = list(await session.scalars(select(ProductViewEvent.viewed_at)))
        assert events == ([before] if existing else [])
