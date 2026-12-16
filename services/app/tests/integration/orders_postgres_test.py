import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.order import Order
from app.models.product import Product
from app.schemas.orders import OrderCreate
from app.services.cart import CartError, CartService
from app.services.orders import OrderError, OrderService


def contact():
    return OrderCreate(
        contact_name="Ivan Ivanov",
        contact_email="ivanov@mail.ru",
        contact_phone="+79991234567",
        delivery_address="Moscow, Lenina 10",
    )


async def seed(factory, *, same_cart=False):
    async with factory() as session:
        product = Product(
            name="Xiaomi Mouse", slug="xiaomi-mouse", price=Decimal("100.00"), stock_quantity=3
        )
        session.add(product)
        await session.flush()
        tokens, carts = [], []
        for _ in range(1 if same_cart else 2):
            service = CartService(session)
            cart, token, _ = await service.current(None, None, create=True)
            session.add(CartItem(cart_id=cart.id, product_id=product.id, quantity=2))
            tokens.append(token)
            carts.append(cart.id)
        await session.commit()
        return product.id, tokens, carts


@pytest.mark.parametrize("same_cart", [False, True])
async def test_parallel_checkout(committed_sessions, same_cart):
    product_id, tokens, carts = await seed(committed_sessions, same_cart=same_cart)
    if same_cart:
        tokens *= 2
    ready = asyncio.Event()
    arrived = 0

    async def checkout(token):
        nonlocal arrived
        async with committed_sessions() as session:
            arrived += 1
            if arrived == 2:
                ready.set()
            await ready.wait()
            try:
                return await OrderService(session).checkout(None, token, contact())
            except (OrderError, CartError) as exc:
                return exc.status

    results = await asyncio.wait_for(
        asyncio.gather(*(checkout(token) for token in tokens)), timeout=15
    )
    assert sum(result == 409 for result in results) == 1
    async with committed_sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 1
        assert (await session.get(Product, product_id)).stock_quantity == 1
        statuses = list(await session.scalars(select(Cart.status)))
        assert statuses.count(CartStatus.CONVERTED) == 1
        assert statuses.count(CartStatus.ACTIVE) == (0 if same_cart else 1)


async def test_cart_update_waits_for_checkout(committed_sessions):
    product_id, tokens, carts = await seed(committed_sessions, same_cart=True)
    async with committed_sessions() as checkout_session:
        service = OrderService(checkout_session)
        await service.carts.current(None, tokens[0])
        started = asyncio.Event()

        async def change_cart():
            async with committed_sessions() as session:
                started.set()
                carts_service = CartService(session)
                with pytest.raises(CartError) as error:
                    cart, _, _ = await carts_service.current(None, tokens[0])
                    await carts_service.add(cart, product_id, 1)
                assert error.value.status == 409

        task = asyncio.create_task(change_cart())
        await started.wait()
        await service.checkout(None, tokens[0], contact())
        await asyncio.wait_for(task, timeout=15)
    async with committed_sessions() as session:
        assert (await session.get(Product, product_id)).stock_quantity == 1
        assert await session.scalar(select(func.count()).select_from(CartItem)) == 0


async def test_snapshot_survives_product_deletion(committed_sessions):
    from sqlalchemy import delete

    from app.models.order_item import OrderItem

    product_id, tokens, _ = await seed(committed_sessions, same_cart=True)
    async with committed_sessions() as session:
        order = await OrderService(session).checkout(None, tokens[0], contact())
    async with committed_sessions() as session:
        await session.execute(delete(Product).where(Product.id == product_id))
        await session.commit()
    async with committed_sessions() as session:
        item = await session.scalar(select(OrderItem).where(OrderItem.order_id == order.id))
        assert item.product_id is None
        assert item.product_name == "Xiaomi Mouse"
        assert item.unit_price == Decimal("100.00")
        assert item.line_total == Decimal("200.00")
