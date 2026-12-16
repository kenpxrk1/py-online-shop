from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.category import Category
from app.models.product import Product
from app.models.product_view import ProductView
from app.models.product_view_event import ProductViewEvent
from app.models.review import Review
from app.schemas.catalog import ProductListQuery, ProductSort
from app.security.tokens import utc_now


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
        """Apply rating filters after grouping reviews by product."""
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

    async def record_view(self, user_id: UUID, product_id: UUID) -> None:
        """Keep the latest timestamp and append every view event."""
        viewed_at = utc_now()
        stmt = insert(ProductView).values(
            user_id=user_id, product_id=product_id, viewed_at=viewed_at
        )
        await self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=[ProductView.user_id, ProductView.product_id],
                set_={"viewed_at": func.greatest(ProductView.viewed_at, stmt.excluded.viewed_at)},
            )
        )
        self.session.add(
            ProductViewEvent(user_id=user_id, product_id=product_id, viewed_at=viewed_at)
        )

    async def history(
        self, user_id: UUID, page: int, page_size: int
    ) -> tuple[list[tuple[datetime, RatedProduct]], int]:
        """Load recent active products with their average ratings."""
        filters = (ProductView.user_id == user_id, Product.is_active.is_(True))
        total = await self.session.scalar(
            select(func.count()).select_from(ProductView).join(Product).where(*filters)
        )
        rows = await self.session.execute(
            select(ProductView.viewed_at, Product, self._rating_expression())
            .select_from(ProductView)
            .join(Product)
            .outerjoin(Review, Review.product_id == Product.id)
            .where(*filters)
            .options(selectinload(Product.categories))
            .group_by(ProductView.id, Product.id)
            .order_by(ProductView.viewed_at.desc(), Product.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return [(date, RatedProduct(product, rating)) for date, product, rating in rows], total or 0

    def add(self, product: Product) -> None:
        self.session.add(product)
