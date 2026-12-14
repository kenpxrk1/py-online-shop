from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.schemas.reviews import (
    ReviewCreate,
    ReviewListQuery,
    ReviewRead,
    ReviewUpdate,
)
from app.services.reviews import (
    ProductNotFoundError,
    ReviewAlreadyExistsError,
    ReviewNotFoundError,
    ReviewPermissionError,
    ReviewService,
)


@pytest.fixture
def service():
    session = AsyncMock()

    review_repository = MagicMock()
    review_repository.list_by_product = AsyncMock()
    review_repository.get_by_id = AsyncMock()
    review_repository.get_by_user_and_product = AsyncMock()
    review_repository.add = MagicMock()
    review_repository.delete = AsyncMock()

    product_repository = MagicMock()
    product_repository.get_with_rating = AsyncMock()

    review_service = ReviewService(session)
    review_service.reviews = review_repository
    review_service.products = product_repository

    return (
        review_service,
        session,
        review_repository,
        product_repository,
    )


def make_review(
    *,
    user_id=None,
    product_id=None,
    rating=5,
    text="Good product",
):
    now = datetime.now(UTC)

    return SimpleNamespace(
        id=uuid4(),
        user_id=user_id or uuid4(),
        product_id=product_id or uuid4(),
        rating=rating,
        text=text,
        created_at=now,
        updated_at=now,
    )


class TestListProductReviews:
    @pytest.mark.asyncio
    async def test_list_reviews_success(self, service):
        service, _, reviews, products = service

        product_id = uuid4()
        first_review = make_review(product_id=product_id, rating=5)
        second_review = make_review(product_id=product_id, rating=3)

        products.get_with_rating.return_value = MagicMock()
        reviews.list_by_product.return_value = (
            [first_review, second_review],
            2,
            Decimal("4.00"),
            2,
        )

        result = await service.list_product_reviews(
            product_id,
            ReviewListQuery(page=1, page_size=10),
        )

        assert result.total == 2
        assert result.rating_count == 2
        assert result.average_rating == Decimal("4.00")
        assert result.pages == 1
        assert len(result.items) == 2
        assert result.items[0].rating == 5
        assert result.items[1].rating == 3

        products.get_with_rating.assert_awaited_once_with(
            product_id,
            active_only=True,
        )

    @pytest.mark.asyncio
    async def test_list_reviews_calculates_pages(self, service):
        service, _, reviews, products = service

        product_id = uuid4()
        products.get_with_rating.return_value = MagicMock()

        reviews.list_by_product.return_value = (
            [make_review()],
            21,
            Decimal("4.00"),
            21,
        )

        result = await service.list_product_reviews(
            product_id,
            ReviewListQuery(page=1, page_size=10),
        )

        assert result.pages == 3

    @pytest.mark.asyncio
    async def test_list_reviews_empty_result(self, service):
        service, _, reviews, products = service

        product_id = uuid4()
        products.get_with_rating.return_value = MagicMock()
        reviews.list_by_product.return_value = (
            [],
            0,
            None,
            0,
        )

        result = await service.list_product_reviews(
            product_id,
            ReviewListQuery(),
        )

        assert result.items == []
        assert result.total == 0
        assert result.pages == 0
        assert result.average_rating is None
        assert result.rating_count == 0

    @pytest.mark.asyncio
    async def test_list_reviews_product_not_found(self, service):
        service, _, reviews, products = service

        products.get_with_rating.return_value = None

        with pytest.raises(ProductNotFoundError):
            await service.list_product_reviews(
                uuid4(),
                ReviewListQuery(),
            )

        reviews.list_by_product.assert_not_awaited()


class TestCreateReview:
    @pytest.mark.asyncio
    async def test_create_review_success(self, service):
        service, session, reviews, products = service

        user_id = uuid4()
        product_id = uuid4()

        products.get_with_rating.return_value = MagicMock()
        reviews.get_by_user_and_product.return_value = None

        async def refresh_review(review):
            review.id = uuid4()
            review.created_at = datetime.now(UTC)
            review.updated_at = datetime.now(UTC)

        session.refresh.side_effect = refresh_review

        result = await service.create_review(
            product_id=product_id,
            user_id=user_id,
            payload=ReviewCreate(
                rating=5,
                text="Excellent",
            ),
        )

        assert isinstance(result, ReviewRead)
        assert result.user_id == user_id
        assert result.product_id == product_id
        assert result.rating == 5
        assert result.text == "Excellent"

        reviews.add.assert_called_once()
        session.commit.assert_awaited_once()
        session.refresh.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_create_review_product_not_found(self, service):
        service, session, reviews, products = service

        products.get_with_rating.return_value = None

        with pytest.raises(ProductNotFoundError):
            await service.create_review(
                product_id=uuid4(),
                user_id=uuid4(),
                payload=ReviewCreate(rating=5),
            )

        reviews.add.assert_not_called()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_create_review_duplicate(self, service):
        service, session, reviews, products = service

        products.get_with_rating.return_value = MagicMock()
        reviews.get_by_user_and_product.return_value = make_review()

        with pytest.raises(ReviewAlreadyExistsError):
            await service.create_review(
                product_id=uuid4(),
                user_id=uuid4(),
                payload=ReviewCreate(rating=5),
            )

        reviews.add.assert_not_called()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_create_review_rolls_back_on_integrity_error(self, service):
        service, session, reviews, products = service

        products.get_with_rating.return_value = MagicMock()
        reviews.get_by_user_and_product.return_value = None

        session.commit.side_effect = IntegrityError(
            "INSERT",
            {},
            Exception("duplicate"),
        )

        with pytest.raises(ReviewAlreadyExistsError):
            await service.create_review(
                product_id=uuid4(),
                user_id=uuid4(),
                payload=ReviewCreate(rating=5),
            )

        session.rollback.assert_awaited_once()


class TestUpdateReview:
    @pytest.mark.asyncio
    async def test_update_review_success(self, service):
        service, session, reviews, _ = service

        user_id = uuid4()
        review = make_review(user_id=user_id, rating=3, text="Old text")
        reviews.get_by_id.return_value = review

        result = await service.update_review(
            review_id=review.id,
            user_id=user_id,
            payload=ReviewUpdate(
                rating=5,
                text="New text",
            ),
        )

        assert result.rating == 5
        assert result.text == "New text"
        session.commit.assert_awaited_once()
        session.refresh.assert_awaited_once_with(review)

    @pytest.mark.asyncio
    async def test_update_review_partial_update(self, service):
        service, session, reviews, _ = service

        user_id = uuid4()
        review = make_review(user_id=user_id, rating=3, text="Old text")
        reviews.get_by_id.return_value = review

        await service.update_review(
            review_id=review.id,
            user_id=user_id,
            payload=ReviewUpdate(text="New text"),
        )

        assert review.rating == 3
        assert review.text == "New text"
        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_review_not_found(self, service):
        service, session, reviews, _ = service

        reviews.get_by_id.return_value = None

        with pytest.raises(ReviewNotFoundError):
            await service.update_review(
                review_id=uuid4(),
                user_id=uuid4(),
                payload=ReviewUpdate(rating=5),
            )

        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_review_forbidden_for_another_user(self, service):
        service, session, reviews, _ = service

        review = make_review()
        reviews.get_by_id.return_value = review

        with pytest.raises(ReviewPermissionError):
            await service.update_review(
                review_id=review.id,
                user_id=uuid4(),
                payload=ReviewUpdate(rating=5),
            )

        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_review_rolls_back_on_commit_error(self, service):
        service, session, reviews, _ = service

        user_id = uuid4()
        review = make_review(user_id=user_id)
        reviews.get_by_id.return_value = review
        session.commit.side_effect = RuntimeError("Database error")

        with pytest.raises(RuntimeError):
            await service.update_review(
                review_id=review.id,
                user_id=user_id,
                payload=ReviewUpdate(rating=4),
            )

        session.rollback.assert_awaited_once()


class TestDeleteReview:
    @pytest.mark.asyncio
    async def test_delete_review_success(self, service):
        service, session, reviews, _ = service

        user_id = uuid4()
        review = make_review(user_id=user_id)
        reviews.get_by_id.return_value = review

        await service.delete_review(
            review_id=review.id,
            user_id=user_id,
        )

        reviews.delete.assert_awaited_once_with(review)
        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_delete_review_not_found(self, service):
        service, session, reviews, _ = service

        reviews.get_by_id.return_value = None

        with pytest.raises(ReviewNotFoundError):
            await service.delete_review(
                review_id=uuid4(),
                user_id=uuid4(),
            )

        reviews.delete.assert_not_awaited()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_review_forbidden_for_another_user(self, service):
        service, session, reviews, _ = service

        review = make_review()
        reviews.get_by_id.return_value = review

        with pytest.raises(ReviewPermissionError):
            await service.delete_review(
                review_id=review.id,
                user_id=uuid4(),
            )

        reviews.delete.assert_not_awaited()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_review_rolls_back_on_commit_error(self, service):
        service, session, reviews, _ = service

        user_id = uuid4()
        review = make_review(user_id=user_id)
        reviews.get_by_id.return_value = review
        session.commit.side_effect = RuntimeError("Database error")

        with pytest.raises(RuntimeError):
            await service.delete_review(
                review_id=review.id,
                user_id=user_id,
            )

        session.rollback.assert_awaited_once()


class TestAdminDeleteReview:
    @pytest.mark.asyncio
    async def test_admin_delete_success(self, service):
        service, session, reviews, _ = service

        review = make_review()
        reviews.get_by_id.return_value = review

        await service.admin_delete_review(review.id)

        reviews.delete.assert_awaited_once_with(review)
        session.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_admin_delete_not_found(self, service):
        service, session, reviews, _ = service

        reviews.get_by_id.return_value = None

        with pytest.raises(ReviewNotFoundError):
            await service.admin_delete_review(uuid4())

        reviews.delete.assert_not_awaited()
        session.commit.assert_not_awaited()
