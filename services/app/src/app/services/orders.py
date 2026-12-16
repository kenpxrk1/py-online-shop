from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cart import CartStatus
from app.models.order import Order, OrderStatus
from app.models.order_item import OrderItem
from app.repositories.orders import OrderRepository
from app.schemas.orders import (
    AdminOrderPage,
    AdminOrderRead,
    OrderCreate,
    OrderListResponse,
    OrderRead,
)
from app.services.cart import CartService
from app.services.order_promotions import OrderPromotionService, discount_amount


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
            if user_id is None and payload.promotion_code is not None:
                raise OrderError(401, "Sign in to use a promotion code")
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
            promotion, grant = await OrderPromotionService(self.session).for_checkout(
                user_id, payload.promotion_code
            )
            discount = (
                discount_amount(total, promotion.discount_percent) if promotion else Decimal("0.00")
            )
            order = Order(
                user_id=user_id,
                status=OrderStatus.PENDING,
                subtotal_amount=total,
                discount_amount=discount,
                total_amount=total - discount,
                order_promotion_id=promotion.id if promotion else None,
                promotion_name_snapshot=promotion.name if promotion else None,
                promotion_code_snapshot=promotion.code if promotion else None,
                discount_percent_snapshot=promotion.discount_percent if promotion else None,
                items=snapshots,
                **payload.model_dump(exclude={"promotion_code"}),
            )
            await self.orders.create(order)
            if grant is not None:
                grant.used_at = datetime.now(UTC)
                grant.order_id = order.id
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

    async def admin_list(
        self, status: OrderStatus | None, user_id: UUID | None, page: int, page_size: int
    ) -> AdminOrderPage:
        orders, total = await self.orders.admin_list(status, user_id, page, page_size)
        return AdminOrderPage(
            items=orders,
            total=total,
            page=page,
            page_size=page_size,
            pages=(total + page_size - 1) // page_size,
        )

    async def admin_detail(self, order_id: UUID) -> AdminOrderRead:
        order = await self.orders.admin_get(order_id)
        if order is None:
            raise OrderError(404, "Order not found")
        return AdminOrderRead.model_validate(order)

    async def change_status(self, order_id: UUID, status: OrderStatus) -> AdminOrderRead:
        try:
            order = await self.orders.admin_get(order_id, lock=True)
            if order is None:
                raise OrderError(404, "Order not found")
            validate_transition(order.status, status)
            if order.status != status:
                order.status = status
                order.updated_at = datetime.now(UTC)
                await self.session.flush()
            result = AdminOrderRead.model_validate(order)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise


TRANSITIONS = {
    OrderStatus.PENDING: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.PROCESSING, OrderStatus.CANCELLED},
    OrderStatus.PROCESSING: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
}


def validate_transition(current: OrderStatus, target: OrderStatus) -> None:
    if current != target and target not in TRANSITIONS.get(current, ()):
        raise OrderError(409, f"Cannot change order status from {current} to {target}")
