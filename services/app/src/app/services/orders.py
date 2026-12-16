from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cart import CartStatus
from app.models.order import Order, OrderStatus
from app.models.order_item import OrderItem
from app.repositories.orders import OrderRepository
from app.schemas.orders import OrderCreate, OrderListResponse, OrderRead
from app.services.cart import CartService


class OrderError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


class OrderService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.orders = OrderRepository(session)
        self.carts = CartService(session)

    async def checkout(
        self, user_id: UUID | None, token: str | None, payload: OrderCreate
    ) -> OrderRead:
        committed = False
        try:
            cart, _, _ = await self.carts.current(user_id, token)
            cart_items = await self.carts.repo.items(cart)
            if not cart_items:
                raise OrderError(409, "Cart is empty")
            products = await self.orders.lock_products([item.product_id for item in cart_items])
            snapshots = []
            total = Decimal("0.00")
            for item in cart_items:
                product = products.get(item.product_id)
                if product is None or not product.is_active:
                    raise OrderError(409, f"Product {item.product_id} is unavailable")
                if product.stock_quantity < item.quantity:
                    raise OrderError(
                        409,
                        f"Insufficient stock for {product.name}: "
                        f"{product.stock_quantity} available",
                    )
                line_total = product.price * item.quantity
                total += line_total
                if total > Decimal("9999999999.99"):
                    raise OrderError(409, "Order total exceeds the supported amount")
                snapshots.append(
                    OrderItem(
                        product_id=product.id,
                        product_name=product.name,
                        unit_price=product.price,
                        quantity=item.quantity,
                        line_total=line_total,
                    )
                )
            order = Order(
                user_id=user_id,
                status=OrderStatus.PENDING,
                total_amount=total,
                items=snapshots,
                **payload.model_dump(),
            )
            await self.orders.create(order)
            for item in cart_items:
                products[item.product_id].stock_quantity -= item.quantity
                await self.session.delete(item)
            cart.status = CartStatus.CONVERTED
            cart.updated_at = datetime.now(UTC)
            await self.session.flush()
            result = OrderRead.model_validate(order)
            await self.session.commit()
            committed = True
            return result
        finally:
            if not committed:
                await self.session.rollback()

    async def get(self, order_id: UUID, user_id: UUID) -> OrderRead:
        order = await self.orders.get(order_id, user_id)
        if order is None:
            raise OrderError(404, "Order not found")
        return OrderRead.model_validate(order)

    async def list(self, user_id: UUID, page: int, page_size: int) -> OrderListResponse:
        orders, total = await self.orders.list(user_id, page, page_size)
        return OrderListResponse(
            items=[OrderRead.model_validate(order) for order in orders],
            total=total,
            page=page,
            page_size=page_size,
            pages=(total + page_size - 1) // page_size,
        )
