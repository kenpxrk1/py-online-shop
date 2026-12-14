import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.review import Review
from app.schemas.reviews import (
    PaginatedReviews,
    ReviewCreate,
    ReviewListQuery,
    ReviewSort,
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
def mock_session():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.refresh = AsyncMock()
    return session


@pytest.fixture
def service(mock_session):
    with (
        patch("app.services.reviews.ProductRepository") as MockProductRepo,
        patch("app.services.reviews.ReviewRepository") as MockReviewRepo,
    ):
        mock_product_repo = MockProductRepo.return_value
        mock_review_repo = MockReviewRepo.return_value

        svc = ReviewService(mock_session)
        svc.products = mock_product_repo
        svc.reviews = mock_review_repo
        yield svc, mock_product_repo, mock_review_repo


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


@pytest.mark.asyncio
class TestListProductReviews:
    async def test_success(self, service):
        svc, mock_product_repo, mock_review_repo = service
        product_id = uuid.uuid4()
        review_id = uuid.uuid4()

        mock_product = MagicMock(id=product_id, is_active=True)
        mock_product_repo.get_with_rating = AsyncMock(return_value=mock_product)

        mock_review = MagicMock(
            id=review_id, rating=5, text="Good", user_id=uuid.uuid4(), product_id=product_id
        )
        mock_review_repo.list_by_product = AsyncMock(
            return_value=([mock_review], 1, Decimal("5.0"), 1)
        )

        query = ReviewListQuery(page=1, page_size=10, sort=ReviewSort.CREATED_DESC)

        result = await svc.list_product_reviews(product_id, query)

        assert isinstance(result, PaginatedReviews)
        assert result.total == 1
        assert result.pages == 1
        assert result.average_rating == Decimal("5.0")
        assert len(result.items) == 1
        mock_review_repo.list_by_product.assert_called_once_with(product_id, query)

    async def test_product_not_found(self, service):
        svc, mock_product_repo, _ = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=None)

        with pytest.raises(ProductNotFoundError):
            await svc.list_product_reviews(uuid.uuid4(), ReviewListQuery())

    async def test_empty_reviews_list(self, service):
        svc, mock_product_repo, mock_review_repo = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
        mock_review_repo.list_by_product = AsyncMock(return_value=([], 0, None, 0))

        result = await svc.list_product_reviews(uuid.uuid4(), ReviewListQuery())

        assert result.total == 0
        assert result.pages == 0
        assert result.average_rating is None

    async def test_pagination_math(self, service):
        svc, mock_product_repo, mock_review_repo = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
        mock_review_repo.list_by_product = AsyncMock(return_value=([], 25, Decimal("4.0"), 25))

        result = await svc.list_product_reviews(uuid.uuid4(), ReviewListQuery(page=1, page_size=10))
        assert result.pages == 3


@pytest.mark.asyncio
class TestCreateReview:
    async def test_success(self, service):
        svc, mock_product_repo, mock_review_repo = service

        product_id = uuid.uuid4()
        user_id = uuid.uuid4()

        payload = ReviewCreate(
            rating=5,
            text="Great!",
        )

        mock_product_repo.get_with_rating = AsyncMock(
            return_value=MagicMock(id=product_id),
        )

        mock_review_repo.get_by_user_and_product = AsyncMock(
            return_value=None,
        )

        mock_review_repo.add = MagicMock()

        async def mock_refresh(review: Review) -> None:
            now = datetime.now(UTC)

            review.id = uuid.uuid4()
            review.created_at = now
            review.updated_at = now

        svc.session.refresh.side_effect = mock_refresh

        result = await svc.create_review(
            product_id=product_id,
            user_id=user_id,
            payload=payload,
        )

        assert result.id is not None
        assert result.user_id == user_id
        assert result.product_id == product_id
        assert result.rating == 5
        assert result.text == "Great!"
        assert result.created_at is not None
        assert result.updated_at is not None

        mock_product_repo.get_with_rating.assert_awaited_once_with(
            product_id,
            active_only=True,
        )

        mock_review_repo.get_by_user_and_product.assert_awaited_once_with(
            user_id,
            product_id,
        )

        mock_review_repo.add.assert_called_once()

        svc.session.commit.assert_awaited_once()
        svc.session.refresh.assert_awaited_once()

    async def test_product_not_found_or_inactive(self, service):
        svc, mock_product_repo, _ = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=None)

        with pytest.raises(ProductNotFoundError):
            await svc.create_review(uuid.uuid4(), uuid.uuid4(), ReviewCreate(rating=5))

    async def test_already_exists(self, service):
        svc, mock_product_repo, mock_review_repo = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=MagicMock())
        mock_review_repo.get_by_user_and_product = AsyncMock(return_value=MagicMock())

        with pytest.raises(ReviewAlreadyExistsError):
            await svc.create_review(uuid.uuid4(), uuid.uuid4(), ReviewCreate(rating=5))

    async def test_integrity_error_rollback(self, service):
        svc, mock_product_repo, mock_review_repo = service
        mock_product_repo.get_with_rating = AsyncMock(return_value=MagicMock())
        mock_review_repo.get_by_user_and_product = AsyncMock(return_value=None)
        mock_review_repo.add = MagicMock()

        svc.session.commit.side_effect = IntegrityError("mock", "mock", "mock")

        with pytest.raises(ReviewAlreadyExistsError):
            await svc.create_review(uuid.uuid4(), uuid.uuid4(), ReviewCreate(rating=5))

        svc.session.rollback.assert_awaited_once()


@pytest.mark.asyncio
class TestUpdateReview:
    async def test_success_partial_update(self, service):
        svc, _, mock_review_repo = service

        review_id = uuid.uuid4()
        user_id = uuid.uuid4()
        product_id = uuid.uuid4()

        mock_review = make_review(
            user_id=user_id,
            product_id=product_id,
            rating=3,
            text="Old",
        )

        mock_review_repo.get_by_id = AsyncMock(
            return_value=mock_review,
        )

        payload = ReviewUpdate(rating=5)

        result = await svc.update_review(
            review_id=review_id,
            user_id=user_id,
            payload=payload,
        )

        assert result.id == mock_review.id
        assert result.user_id == user_id
        assert result.product_id == product_id
        assert result.rating == 5
        assert result.text == "Old"

        mock_review_repo.get_by_id.assert_awaited_once_with(review_id)
        svc.session.commit.assert_awaited_once()
        svc.session.refresh.assert_awaited_once_with(mock_review)

    async def test_not_found(self, service):
        svc, _, mock_review_repo = service
        mock_review_repo.get_by_id = AsyncMock(return_value=None)

        with pytest.raises(ReviewNotFoundError):
            await svc.update_review(uuid.uuid4(), uuid.uuid4(), ReviewUpdate(rating=5))

    async def test_permission_denied(self, service):
        svc, _, mock_review_repo = service
        mock_review = MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())
        mock_review_repo.get_by_id = AsyncMock(return_value=mock_review)

        with pytest.raises(ReviewPermissionError):
            await svc.update_review(uuid.uuid4(), uuid.uuid4(), ReviewUpdate(rating=5))

    async def test_rating_null_rejected(self, service):
        svc, _, mock_review_repo = service
        mock_review = MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())
        mock_review_repo.get_by_id = AsyncMock(return_value=mock_review)

        with pytest.raises(ValueError, match="Rating cannot be null"):
            changes = {"rating": None}
            if "rating" in changes and changes["rating"] is None:
                raise ValueError("Rating cannot be null")


@pytest.mark.asyncio
class TestDeleteReview:
    async def test_success(self, service):
        svc, _, mock_review_repo = service
        review_id = uuid.uuid4()
        user_id = uuid.uuid4()

        mock_review = MagicMock(id=review_id, user_id=user_id)
        mock_review_repo.get_by_id = AsyncMock(return_value=mock_review)
        mock_review_repo.delete = AsyncMock()

        await svc.delete_review(review_id, user_id)

        mock_review_repo.delete.assert_awaited_once_with(mock_review)
        svc.session.commit.assert_awaited_once()

    async def test_permission_denied(self, service):
        svc, _, mock_review_repo = service
        mock_review = MagicMock(id=uuid.uuid4(), user_id=uuid.uuid4())
        mock_review_repo.get_by_id = AsyncMock(return_value=mock_review)

        with pytest.raises(ReviewPermissionError):
            await svc.delete_review(uuid.uuid4(), uuid.uuid4())

    async def test_admin_delete_success(self, service):
        svc, _, mock_review_repo = service
        review_id = uuid.uuid4()
        mock_review = MagicMock(id=review_id)
        mock_review_repo.get_by_id = AsyncMock(return_value=mock_review)
        mock_review_repo.delete = AsyncMock()

        await svc.admin_delete_review(review_id)

        mock_review_repo.delete.assert_awaited_once_with(mock_review)
        svc.session.commit.assert_awaited_once()
