from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.reviews import (
    PaginatedReviews,
    ReviewCreate,
    ReviewListQuery,
    ReviewRead,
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

router = APIRouter(tags=["Reviews"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]

UserDep = Annotated[
    User,
    Depends(require_roles(UserRole.USER, UserRole.ADMIN)),
]

AdminDep = Annotated[
    User,
    Depends(require_roles(UserRole.ADMIN)),
]


@router.get(
    "/products/{product_id}/reviews",
    response_model=PaginatedReviews,
)
async def get_product_reviews(
    product_id: UUID,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
    sort: Annotated[ReviewSort, Query()] = ReviewSort.CREATED_DESC,
) -> PaginatedReviews:
    """List reviews for a product."""
    service = ReviewService(session)

    query = ReviewListQuery(
        page=page,
        page_size=page_size,
        sort=sort,
    )

    try:
        return await service.list_product_reviews(product_id, query)
    except ProductNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        ) from None


@router.post(
    "/products/{product_id}/reviews",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_product_review(
    product_id: UUID,
    payload: ReviewCreate,
    session: SessionDep,
    current_user: UserDep,
) -> ReviewRead:
    """Submit a product rating and optional review."""
    service = ReviewService(session)

    try:
        return await service.create_review(
            product_id=product_id,
            user_id=current_user.id,
            payload=payload,
        )
    except ProductNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        ) from None
    except ReviewAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already reviewed this product",
        ) from None


@router.patch(
    "/reviews/{review_id}",
    response_model=ReviewRead,
)
async def update_review(
    review_id: UUID,
    payload: ReviewUpdate,
    session: SessionDep,
    current_user: UserDep,
) -> ReviewRead:
    """Edit your review."""
    service = ReviewService(session)

    try:
        return await service.update_review(
            review_id=review_id,
            user_id=current_user.id,
            payload=payload,
        )
    except ReviewNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review not found",
        ) from None
    except ReviewPermissionError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot modify another user's review",
        ) from None


@router.delete(
    "/reviews/{review_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_review(
    review_id: UUID,
    session: SessionDep,
    current_user: UserDep,
) -> None:
    """Delete your review."""
    service = ReviewService(session)

    try:
        await service.delete_review(
            review_id=review_id,
            user_id=current_user.id,
        )
    except ReviewNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review not found",
        ) from None
    except ReviewPermissionError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot delete another user's review",
        ) from None


@router.delete(
    "/admin/reviews/{review_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_delete_review(
    review_id: UUID,
    session: SessionDep,
    current_user: AdminDep,
) -> None:
    """Remove a review as an administrator."""
    service = ReviewService(session)

    try:
        await service.admin_delete_review(review_id)
    except ReviewNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review not found",
        ) from None
