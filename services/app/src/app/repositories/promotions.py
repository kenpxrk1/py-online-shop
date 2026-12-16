from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.product import Product
from app.models.promotion import Promotion


class PromotionRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _visible(now: datetime):
        """Require a current promotion with at least one active product."""
        return (
            Promotion.is_active.is_(True),
            Promotion.starts_at <= now,
            Promotion.ends_at > now,
            Promotion.products.any(Product.is_active.is_(True)),
        )

    @staticmethod
    def _products(public: bool):
        relationship = (
            Promotion.products.and_(Product.is_active.is_(True)) if public else Promotion.products
        )
        return selectinload(relationship)

    async def get(
        self, promotion_id: UUID, *, public_at: datetime | None = None, lock: bool = False
    ) -> Promotion | None:
        stmt = select(Promotion).where(Promotion.id == promotion_id)
        if public_at is not None:
            stmt = stmt.where(*self._visible(public_at))
        if lock:
            stmt = stmt.with_for_update()
        return await self.session.scalar(
            stmt.options(self._products(public_at is not None)).execution_options(
                populate_existing=True
            )
        )

    async def list(
        self,
        page: int,
        page_size: int,
        *,
        public_at: datetime | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[Promotion], int]:
        if public_at is not None:
            filters = self._visible(public_at)
            order = (Promotion.starts_at.asc(), Promotion.id.asc())
        else:
            filters = () if is_active is None else (Promotion.is_active.is_(is_active),)
            order = (Promotion.created_at.desc(), Promotion.id.desc())

        total = await self.session.scalar(
            select(func.count()).select_from(Promotion).where(*filters)
        )
        rows = await self.session.scalars(
            select(Promotion)
            .where(*filters)
            .options(self._products(public_at is not None))
            .order_by(*order)
            .offset((page - 1) * page_size)
            .limit(page_size)
            .execution_options(populate_existing=True)
        )
        return list(rows), total or 0

    async def products_for_update(self, ids: list[UUID]) -> list[Product]:
        return list(
            await self.session.scalars(
                select(Product)
                .where(Product.id.in_(ids))
                .order_by(Product.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        )

    def add(self, promotion: Promotion) -> None:
        self.session.add(promotion)
