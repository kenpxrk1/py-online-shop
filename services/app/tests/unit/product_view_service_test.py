from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.product_view_event import ProductViewEvent
from app.repositories.products import ProductRepository, RatedProduct
from app.services.catalog import CatalogService, ProductNotFoundError


async def test_only_authenticated_views_write_the_same_key():
    session = AsyncMock()
    service = CatalogService(session)
    service.products = AsyncMock()
    user = uuid4()
    now = datetime.now(UTC)
    product = Product(
        id=uuid4(),
        name="Coffee",
        slug="coffee",
        price=Decimal("100"),
        stock_quantity=10,
        created_at=now,
        updated_at=now,
    )
    service.products.get_with_rating.return_value = RatedProduct(product, None)
    await service.get_product(product.id)
    service.products.record_view.assert_not_awaited()
    for _ in range(2):
        await service.get_product(product.id, user)
        service.products.record_view.assert_awaited_with(user, product.id)
    assert session.commit.await_count == 2


async def test_missing_product_is_not_recorded():
    service = CatalogService(AsyncMock())
    service.products = AsyncMock()
    service.products.get_with_rating.return_value = None
    with pytest.raises(ProductNotFoundError):
        await service.get_product(uuid4(), uuid4())
    service.products.record_view.assert_not_awaited()


async def test_repository_appends_a_new_event_on_each_view(monkeypatch):
    session = AsyncMock(spec=AsyncSession)
    repo = ProductRepository(session)
    user, product = uuid4(), uuid4()
    now = datetime.now(UTC)
    monkeypatch.setattr("app.repositories.products.utc_now", lambda: now)
    await repo.record_view(user, product)
    await repo.record_view(user, product)
    first, second = [call.args[0] for call in session.add.call_args_list]
    assert first is not second
    for event in (first, second):
        assert isinstance(event, ProductViewEvent)
        assert (event.user_id, event.product_id, event.viewed_at) == (user, product, now)
    session.commit.assert_not_awaited()
