from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import event, func, select

from app.models.cart import Cart, CartStatus
from app.models.cart_item import CartItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.schemas.orders import OrderCreate
from app.services.orders import OrderService


@pytest.mark.parametrize(
    "table,operation",
    [
        ("orders", "INSERT"),
        ("order_items", "INSERT"),
        ("products", "UPDATE"),
        ("carts", "UPDATE"),
        ("commit", "COMMIT"),
    ],
)
async def test_checkout_rolls_back_every_stage(session_factory, table, operation):
    async with session_factory() as session:
        product = Product(
            name="Huawei FreeBuds",
            slug="huawei-freebuds",
            price=Decimal("100.00"),
            stock_quantity=3,
        )
        service = OrderService(session)
        cart, token, _ = await service.carts.current(None, None, create=True)
        session.add(product)
        await session.flush()
        session.add(CartItem(cart_id=cart.id, product_id=product.id, quantity=2))
        await session.commit()
        cart_id, product_id = cart.id, product.id

        def fail_statement(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith(operation) and table in statement:
                raise RuntimeError("Database error")

        engine = session.bind.sync_engine
        event.listen(engine, "before_cursor_execute", fail_statement)
        try:
            with (
                patch.object(session, "commit", side_effect=RuntimeError("Database error"))
                if table == "commit"
                else patch.object(session, "commit", wraps=session.commit)
            ):
                with pytest.raises(RuntimeError, match="Database error"):
                    await service.checkout(
                        None,
                        token,
                        OrderCreate(
                            contact_name="Ivan Ivanov",
                            contact_email="ivanov@mail.ru",
                            contact_phone="+79991234567",
                            delivery_address="Moscow, Lenina 10",
                        ),
                    )
        finally:
            event.remove(engine, "before_cursor_execute", fail_statement)
        assert not session.in_transaction()
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Order)) == 0
        assert await session.scalar(select(func.count()).select_from(OrderItem)) == 0
        assert (await session.get(Cart, cart_id)).status == CartStatus.ACTIVE
        assert (await session.get(Product, product_id)).stock_quantity == 3
        assert await session.scalar(select(func.count()).select_from(CartItem)) == 1
