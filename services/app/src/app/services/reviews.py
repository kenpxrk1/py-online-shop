from math import ceil
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.review import Review
from app.repositories.products import ProductRepository
from app.repositories.reviews import ReviewRepository
from app.schemas.reviews import (
    PaginatedReviews,
    ReviewCreate,
    ReviewListQuery,
    ReviewRead,
    ReviewUpdate,
)


class ProductNotFoundError(Exception):
    pass


class ReviewNotFoundError(Exception):
    pass


class ReviewAlreadyExistsError(Exception):
    pass


class ReviewPermissionError(Exception):
    pass


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.reviews = ReviewRepository(session)
        self.products = ProductRepository(session)

    async def list_product_reviews(
        self,
        product_id: UUID,
        query: ReviewListQuery,
    ) -> PaginatedReviews:
        product = await self.products.get_with_rating(
            product_id,
            active_only=True,
        )
        if product is None:
            raise ProductNotFoundError

        reviews, total, average_rating, rating_count = await self.reviews.list_by_product(
            product_id, query
        )

        return PaginatedReviews(
            items=[ReviewRead.model_validate(review) for review in reviews],
            total=total,
            page=query.page,
            page_size=query.page_size,
            pages=ceil(total / query.page_size) if total else 0,
            average_rating=average_rating,
            rating_count=rating_count,
        )

    async def create_review(
        self,
        product_id: UUID,
        user_id: UUID,
        payload: ReviewCreate,
    ) -> ReviewRead:
        product = await self.products.get_with_rating(
            product_id,
            active_only=True,
        )
        if product is None:
            raise ProductNotFoundError

        existing_review = await self.reviews.get_by_user_and_product(
            user_id,
            product_id,
        )
        if existing_review is not None:
            raise ReviewAlreadyExistsError

        review = Review(
            user_id=user_id,
            product_id=product_id,
            rating=payload.rating,
            text=payload.text,
        )
        self.reviews.add(review)

        try:
            await self.session.commit()
        except IntegrityError as error:
            await self.session.rollback()
            # Защита от гонки: два параллельных запроса
            # могут пройти проверку existing_review одновременно.
            raise ReviewAlreadyExistsError from error
        except Exception:
            await self.session.rollback()
            raise

        await self.session.refresh(review)

        return ReviewRead.model_validate(review)

    async def update_review(
        self,
        review_id: UUID,
        user_id: UUID,
        payload: ReviewUpdate,
    ) -> ReviewRead:
        review = await self.reviews.get_by_id(review_id)
        if review is None:
            raise ReviewNotFoundError

        if review.user_id != user_id:
            raise ReviewPermissionError

        changes = payload.model_dump(exclude_unset=True)

        # rating не может быть NULL в БД.
        # При PATCH отсутствие поля допустимо, явный null — нет.
        if "rating" in changes and changes["rating"] is None:
            raise ValueError("Rating cannot be null")

        for field, value in changes.items():
            setattr(review, field, value)

        await self._commit()
        await self.session.refresh(review)

        return ReviewRead.model_validate(review)

    async def delete_review(
        self,
        review_id: UUID,
        user_id: UUID,
    ) -> None:
        review = await self.reviews.get_by_id(review_id)
        if review is None:
            raise ReviewNotFoundError

        if review.user_id != user_id:
            raise ReviewPermissionError

        await self.reviews.delete(review)
        await self._commit()

    async def admin_delete_review(self, review_id: UUID) -> None:
        review = await self.reviews.get_by_id(review_id)
        if review is None:
            raise ReviewNotFoundError

        await self.reviews.delete(review)
        await self._commit()

    async def _commit(self) -> None:
        try:
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
