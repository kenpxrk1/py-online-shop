from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.order import Order, OrderStatus
from app.models.product import Product


class OrderRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_products(self, product_ids: list[UUID]) -> dict[UUID, Product]:
        """Lock products in a stable order across concurrent checkouts."""
        products = await self.session.scalars(
            select(Product)
            .where(Product.id.in_(product_ids))
            .order_by(Product.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {product.id: product for product in products}

    async def create(self, order: Order) -> None:
        self.session.add(order)
        await self.session.flush()

    async def get(self, order_id: UUID, user_id: UUID) -> Order | None:
        return await self.session.scalar(
            select(Order)
            .where(Order.id == order_id, Order.user_id == user_id)
            .options(selectinload(Order.items))
        )

    async def list(self, user_id: UUID, page: int, page_size: int) -> tuple[list[Order], int]:
        condition = Order.user_id == user_id
        total = await self.session.scalar(select(func.count()).select_from(Order).where(condition))
        orders = await self.session.scalars(
            select(Order)
            .where(condition)
            .options(selectinload(Order.items))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(orders), total or 0

    async def admin_list(
        self, status: OrderStatus | None, user_id: UUID | None, page: int, page_size: int
    ) -> tuple[list[Order], int]:
        filters = []
        if status is not None:
            filters.append(Order.status == status)
        if user_id is not None:
            filters.append(Order.user_id == user_id)
        total = await self.session.scalar(select(func.count()).select_from(Order).where(*filters))
        orders = await self.session.scalars(
            select(Order)
            .where(*filters)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(orders), total or 0

    async def admin_get(self, order_id: UUID, *, lock: bool = False) -> Order | None:
        stmt = select(Order).where(Order.id == order_id).options(selectinload(Order.items))
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(stmt)
