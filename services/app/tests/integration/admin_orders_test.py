from datetime import timedelta
from decimal import Decimal

from app.models.order import Order, OrderStatus
from app.models.user import User
from app.security.tokens import utc_now
from app.services.orders import OrderService


async def test_filter_and_update_orders(session_factory):
    async with session_factory() as session:
        user = User(
            email="ivanov@mail.ru", first_name="Ivan", last_name="Ivanov", password_hash="unused"
        )
        details = dict(
            contact_name="Ivan Ivanov",
            contact_email=user.email,
            contact_phone="+79991234567",
            delivery_address="Moscow",
            subtotal_amount=Decimal("100"),
            discount_amount=Decimal("10"),
            total_amount=Decimal("90"),
            promotion_code_snapshot="SALE10",
            discount_percent_snapshot=Decimal("10"),
            promotion_name_snapshot="Sale",
        )
        guest = Order(**details, created_at=utc_now() - timedelta(days=1))
        order = Order(**details, user=user)
        session.add_all([guest, order])
        await session.commit()
        service = OrderService(session)
        page = await service.admin_list(None, None, 1, 1)
        assert page.total == page.pages == 2 and page.items[0].id == order.id
        assert (await service.admin_list(None, user.id, 1, 20)).total == 1
        await service.change_status(order.id, OrderStatus.CONFIRMED)
    async with session_factory() as session:
        service = OrderService(session)
        assert (await service.admin_list(OrderStatus.PENDING, user.id, 1, 20)).total == 0
        confirmed = await service.admin_list(OrderStatus.CONFIRMED, None, 1, 20)
        assert confirmed.total == 1 and confirmed.items[0].id == order.id
        saved = await service.admin_detail(order.id)
        assert all(getattr(saved, key) == value for key, value in details.items())
