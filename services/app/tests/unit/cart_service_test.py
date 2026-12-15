import hashlib

import pytest

from app.models.product import Product
from app.services.cart import CartError, CartService, generate_guest_token, hash_guest_token


def test_guest_token():
    first, second = generate_guest_token(), generate_guest_token()
    assert first != second and len(first) >= 43
    assert hash_guest_token(first) == hashlib.sha256(first.encode()).hexdigest()
    assert len(hash_guest_token(first)) == 64


@pytest.mark.parametrize(
    "active,stock,quantity,status",
    [(True, 5, 5, None), (True, 0, 1, 409), (True, 5, 6, 409), (False, 5, 1, 404)],
)
def test_stock_validation(active, stock, quantity, status):
    product = Product(
        name="Apple Keyboard",
        slug="apple-keyboard",
        is_active=active,
        stock_quantity=stock,
    )
    if status:
        with pytest.raises(CartError) as error:
            CartService.available(product, quantity)
        assert error.value.status == status
    else:
        CartService.available(product, quantity)


def test_missing_product_merge_conflict():
    with pytest.raises(CartError) as error:
        CartService.available(None, 1, merging=True)
    assert error.value.status == 409
