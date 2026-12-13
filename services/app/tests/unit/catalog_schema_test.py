from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.catalog import ProductCreate, ProductListQuery, ProductSort


def test_product_create_rejects_duplicate_categories() -> None:
    audio_category_id = uuid4()

    with pytest.raises(ValidationError, match="must not contain duplicates"):
        ProductCreate(
            name="Wireless Headphones",
            slug="wireless-headphones",
            price=Decimal("7990.00"),
            category_ids=[audio_category_id, audio_category_id],
        )


def test_product_list_query_validates_price_range_and_sort_whitelist() -> None:
    with pytest.raises(ValidationError, match="min_price must not be greater"):
        ProductListQuery(min_price=Decimal("9000.00"), max_price=Decimal("5000.00"))

    query = ProductListQuery(sort="price_asc", page=2, page_size=10)
    assert query.sort is ProductSort.PRICE_ASC
    assert query.page == 2
