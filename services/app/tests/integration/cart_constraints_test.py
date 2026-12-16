from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.product import Product
from app.models.user import User


async def test_active_user_uniqueness(session_factory):
    async with session_factory() as session:
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        session.add(user)
        await session.commit()
        session.add_all([Cart(user_id=user.id), Cart(user_id=user.id)])
        with pytest.raises(IntegrityError, match="uq_carts_active_user"):
            await session.commit()
        await session.rollback()
        assert await session.scalar(select(Cart)) is None


@pytest.fixture
async def cart_with_item(session_factory):
    async with session_factory() as session:
        cart = Cart(guest_token_hash="guest-token-hash")
        product = Product(name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100.00"))
        item = CartItem(cart=cart, product=product, quantity=2)
        session.add(item)
        await session.commit()
        return cart.id, product.id, item.id


@pytest.mark.parametrize(
    ("quantity", "product_exists", "constraint"),
    [
        (2, True, "cart_product"),
        (0, True, "ck_cart_items_quantity_positive"),
        (2, False, "fk_cart_items_product_id_products"),
        (None, True, "not-null"),
    ],
)
async def test_invalid_cart_item_is_rejected(
    session_factory, cart_with_item, quantity, product_exists, constraint
):
    cart_id, product_id, item_id = cart_with_item
    async with session_factory() as session:
        if quantity is None:
            item = await session.get(CartItem, item_id)
            item.quantity = None
        else:
            session.add(
                CartItem(
                    cart_id=cart_id,
                    product_id=product_id if product_exists else uuid4(),
                    quantity=quantity,
                )
            )
        with pytest.raises(IntegrityError, match=constraint):
            await session.commit()
        await session.rollback()
        assert (await session.scalars(select(CartItem.id))).all() == [item_id]


async def test_cart_deletion_cascades_and_product_deletion_is_restricted(
    session_factory, cart_with_item
):
    cart_id, product_id, item_id = cart_with_item
    async with session_factory() as session:
        item = await session.get(CartItem, item_id)
        cart = await session.get(Cart, cart_id)
        product = await session.get(Product, product_id)
        assert isinstance(item.id, UUID)
        assert cart.status is CartStatus.ACTIVE
        assert item.created_at.utcoffset() is not None
        assert product.price.as_tuple() == Decimal("100.00").as_tuple()

        with pytest.raises(IntegrityError, match="fk_cart_items_product_id_products"):
            await session.execute(delete(Product).where(Product.id == product_id))
        await session.rollback()

        await session.execute(delete(Cart).where(Cart.id == cart_id))
        await session.commit()
        assert await session.get(CartItem, item_id) is None
        assert await session.get(Product, product_id) is not None
