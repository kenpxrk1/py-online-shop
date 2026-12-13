from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.product_category import ProductCategory


class CategoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_all(self) -> list[Category]:
        result = await self.session.execute(select(Category).order_by(Category.name, Category.id))
        return list(result.scalars())

    async def get_by_id(self, category_id: UUID) -> Category | None:
        result = await self.session.execute(select(Category).where(Category.id == category_id))
        return result.scalar_one_or_none()

    async def get_by_ids(self, category_ids: list[UUID]) -> list[Category]:
        if not category_ids:
            return []
        result = await self.session.execute(select(Category).where(Category.id.in_(category_ids)))
        return list(result.scalars())

    async def product_count(self, category_id: UUID) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(ProductCategory)
            .where(ProductCategory.category_id == category_id)
        )
        return int(result.scalar_one())

    def add(self, category: Category) -> None:
        self.session.add(category)

    async def delete(self, category: Category) -> None:
        await self.session.delete(category)
