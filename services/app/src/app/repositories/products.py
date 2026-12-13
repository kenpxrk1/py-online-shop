from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.category import Category
from app.models.product import Product
from app.models.review import Review
from app.schemas.catalog import ProductListQuery, ProductSort


@dataclass(frozen=True)
class RatedProduct:
    product: Product
    rating: Decimal | None


class ProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _rating_expression():
        return func.avg(Review.rating)

    def _filtered_statement(
        self, query: ProductListQuery
    ) -> Select[tuple[Product, Decimal | None]]:
        rating = self._rating_expression()
        statement = (
            select(Product, rating.label("rating"))
            .outerjoin(Review, Review.product_id == Product.id)
            .options(selectinload(Product.categories))
            .where(Product.is_active.is_(True))
            .group_by(Product.id)
        )
        if query.category_id is not None:
            statement = statement.where(Product.categories.any(Category.id == query.category_id))
        if query.min_price is not None:
            statement = statement.where(Product.price >= query.min_price)
        if query.max_price is not None:
            statement = statement.where(Product.price <= query.max_price)
        if query.min_rating is not None:
            statement = statement.having(rating >= query.min_rating)
        return statement

    def _ordered_statement(self, statement: Select, sort: ProductSort) -> Select:
        rating = self._rating_expression()
        order_by = {
            ProductSort.CREATED_DESC: (Product.created_at.desc(), Product.id.asc()),
            ProductSort.PRICE_ASC: (Product.price.asc(), Product.id.asc()),
            ProductSort.PRICE_DESC: (Product.price.desc(), Product.id.asc()),
            ProductSort.RATING_DESC: (rating.is_(None), rating.desc(), Product.id.asc()),
        }
        return statement.order_by(*order_by[sort])

    async def list_active(self, query: ProductListQuery) -> tuple[list[RatedProduct], int]:
        statement = self._filtered_statement(query)
        total_result = await self.session.execute(
            select(func.count()).select_from(
                statement.with_only_columns(Product.id).order_by(None).subquery()
            )
        )
        total = int(total_result.scalar_one())
        page_result = await self.session.execute(
            self._ordered_statement(statement, query.sort)
            .limit(query.page_size)
            .offset((query.page - 1) * query.page_size)
        )
        return [RatedProduct(product, rating) for product, rating in page_result.all()], total

    async def get_with_rating(self, product_id: UUID, *, active_only: bool) -> RatedProduct | None:
        rating = self._rating_expression()
        statement = (
            select(Product, rating.label("rating"))
            .outerjoin(Review, Review.product_id == Product.id)
            .options(selectinload(Product.categories))
            .where(Product.id == product_id)
            .group_by(Product.id)
        )
        if active_only:
            statement = statement.where(Product.is_active.is_(True))
        result = await self.session.execute(statement)
        row = result.one_or_none()
        return RatedProduct(*row) if row is not None else None

    async def get_by_id(self, product_id: UUID) -> Product | None:
        result = await self.session.execute(
            select(Product)
            .options(selectinload(Product.categories))
            .where(Product.id == product_id)
        )
        return result.scalar_one_or_none()

    def add(self, product: Product) -> None:
        self.session.add(product)
