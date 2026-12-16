from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.review import Review
from app.schemas.reviews import ReviewListQuery, ReviewSort


class ReviewRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _ordered_statement(
        self,
        statement: Select[tuple[Review]],
        sort: ReviewSort,
    ) -> Select[tuple[Review]]:
        order_by = {
            ReviewSort.CREATED_DESC: (
                Review.created_at.desc(),
                Review.id.asc(),
            ),
            ReviewSort.CREATED_ASC: (
                Review.created_at.asc(),
                Review.id.asc(),
            ),
            ReviewSort.RATING_DESC: (
                Review.rating.desc(),
                Review.created_at.desc(),
                Review.id.asc(),
            ),
            ReviewSort.RATING_ASC: (
                Review.rating.asc(),
                Review.created_at.desc(),
                Review.id.asc(),
            ),
        }

        return statement.order_by(*order_by[sort])

    async def list_by_product(
        self,
        product_id: UUID,
        query: ReviewListQuery,
    ) -> tuple[list[Review], int, Decimal | None, int]:
        """Calculate the rating across all reviews before pagination."""
        aggregate_result = await self.session.execute(
            select(
                func.count(Review.id),
                func.avg(Review.rating),
            ).where(Review.product_id == product_id)
        )

        total, average_rating = aggregate_result.one()

        statement = select(Review).where(Review.product_id == product_id)

        statement = self._ordered_statement(statement, query.sort)

        statement = statement.limit(query.page_size).offset((query.page - 1) * query.page_size)

        result = await self.session.execute(statement)
        reviews = list(result.scalars().all())

        return reviews, total, average_rating, total

    async def get_by_id(self, review_id: UUID) -> Review | None:
        result = await self.session.execute(select(Review).where(Review.id == review_id))
        return result.scalar_one_or_none()

    async def get_by_user_and_product(
        self,
        user_id: UUID,
        product_id: UUID,
    ) -> Review | None:
        result = await self.session.execute(
            select(Review).where(
                Review.user_id == user_id,
                Review.product_id == product_id,
            )
        )
        return result.scalar_one_or_none()

    def add(self, review: Review) -> None:
        self.session.add(review)

    async def delete(self, review: Review) -> None:
        await self.session.delete(review)
