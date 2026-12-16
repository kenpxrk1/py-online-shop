from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, event, select, text
from sqlalchemy.exc import IntegrityError

from app.models.product import Product
from app.models.promotion import Promotion
from app.models.promotion_product import PromotionProduct
from app.schemas.promotions import PromotionCreate, PromotionUpdate
from app.services.promotions import PromotionService

NOW = datetime(2026, 12, 16, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture
async def product_ids(session_factory):
    async with session_factory() as session:
        mouse = Product(name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100"))
        headphones = Product(name="Huawei FreeBuds", slug="huawei-freebuds", price=Decimal("200"))
        session.add_all([mouse, headphones])
        await session.commit()
        return mouse.id, headphones.id


def promotion_payload(*product_ids):
    return PromotionCreate(
        name="Electronics sale",
        discount_percent=Decimal("15.50"),
        starts_at=NOW - DAY,
        ends_at=NOW + DAY,
        product_ids=list(product_ids),
        is_active=True,
    )


async def test_shared_products_and_cascades(session_factory, product_ids):
    mouse, headphones = product_ids
    async with session_factory() as session:
        service = PromotionService(session)
        first = await service.create(promotion_payload(mouse, headphones))
        second = await service.create(promotion_payload(mouse))
        assert isinstance(first.discount_percent, Decimal)
        assert first.discount_percent == Decimal("15.50")
        assert first.starts_at.utcoffset() == timedelta(0)
        assert {p.id for p in first.products} == {mouse, headphones}
        assert [p.id for p in second.products] == [mouse]

        session.add(PromotionProduct(promotion_id=second.id, product_id=mouse))
        with pytest.raises(IntegrityError, match="pk_promotion_products"):
            await session.commit()
        await session.rollback()

        session.add(PromotionProduct(promotion_id=second.id, product_id=uuid4()))
        with pytest.raises(IntegrityError, match="fk_promotion_products_product_id_products"):
            await session.commit()
        await session.rollback()

        await session.execute(delete(Product).where(Product.id == mouse))
        await session.execute(delete(Promotion).where(Promotion.id == first.id))
        await session.commit()
        assert await session.scalar(select(PromotionProduct.product_id)) is None
        assert await session.get(Promotion, second.id) is not None
        assert await session.get(Product, headphones) is not None


@pytest.mark.parametrize(
    ("discount", "end", "constraint"),
    [
        ("0", NOW + DAY, "ck_promotions_valid_discount_percent"),
        ("100.01", NOW + DAY, "ck_promotions_valid_discount_percent"),
        ("10", NOW, "ck_promotions_valid_period"),
    ],
)
async def test_database_enforces_discount_and_period(session_factory, discount, end, constraint):
    async with session_factory() as session:
        session.add(
            Promotion(name="Sale", discount_percent=Decimal(discount), starts_at=NOW, ends_at=end)
        )
        with pytest.raises(IntegrityError, match=constraint):
            await session.commit()
        await session.rollback()
        assert await session.scalar(select(Promotion.id)) is None


async def test_failed_link_write_rolls_back_create_and_replacement(session_factory, product_ids):
    mouse, headphones = product_ids
    async with session_factory() as session:
        service = PromotionService(session)
        original = await service.create(promotion_payload(mouse))
        # Reject the new link in PostgreSQL after the write has started.
        await session.execute(
            text(
                "ALTER TABLE promotion_products ADD CONSTRAINT reject_new_link "
                f"CHECK (product_id <> '{headphones}')"
            )
        )
        await session.commit()

        with pytest.raises(IntegrityError, match="reject_new_link"):
            await service.create(promotion_payload(headphones))
        with pytest.raises(IntegrityError, match="reject_new_link"):
            await service.update(
                original.id, PromotionUpdate(name="New name", product_ids=[headphones])
            )
        assert (await session.scalars(select(Promotion.id))).all() == [original.id]
        current = await service.admin_detail(original.id)
        assert current.name == original.name
        assert [p.id for p in current.products] == [mouse]


async def test_list_loads_products_in_one_batch(
    session_factory, db_engine, product_ids, monkeypatch
):
    monkeypatch.setattr("app.services.promotions.utc_now", lambda: NOW)
    async with session_factory() as session:
        service = PromotionService(session)
        for _ in range(4):
            await service.create(promotion_payload(*product_ids))
        product = await session.get(Product, product_ids[0])
        product.is_active = False
        await session.commit()

        statements = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().startswith("SELECT"):
                statements.append(statement)

        event.listen(db_engine.sync_engine, "before_cursor_execute", capture)
        try:
            page = await service.public_list(page=1, page_size=3)
        finally:
            event.remove(db_engine.sync_engine, "before_cursor_execute", capture)
        assert page.total == 4 and len(page.items) == 3
        assert all([p.id for p in row.products] == [product_ids[1]] for row in page.items)
        assert len(statements) == 3  # Count, page, and one batched product query.
