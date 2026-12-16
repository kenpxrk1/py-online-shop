from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.catalog import CategoryCreate, CategoryRead, CategoryUpdate
from app.services.catalog import (
    CatalogService,
    CategoryInUseError,
    CategoryNotFoundError,
    ResourceConflictError,
)

router = APIRouter(tags=["Categories"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]
AdminDep = Annotated[User, Depends(require_roles(UserRole.ADMIN))]


@router.get("", response_model=list[CategoryRead], summary="List categories")
async def list_categories(session: SessionDep) -> list[CategoryRead]:
    """List catalog categories."""
    categories = await CatalogService(session).list_categories()
    return [CategoryRead.model_validate(category) for category in categories]


@router.get("/{category_id}", response_model=CategoryRead, summary="Get a category")
async def get_category(category_id: UUID, session: SessionDep) -> CategoryRead:
    """Return a category by ID."""
    try:
        return CategoryRead.model_validate(await CatalogService(session).get_category(category_id))
    except CategoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Category not found"
        ) from None


@router.post(
    "",
    response_model=CategoryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a category",
)
async def create_category(
    payload: CategoryCreate, session: SessionDep, _: AdminDep
) -> CategoryRead:
    """Create a catalog category."""
    try:
        return CategoryRead.model_validate(await CatalogService(session).create_category(payload))
    except ResourceConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Category slug already exists"
        ) from None


@router.patch("/{category_id}", response_model=CategoryRead, summary="Update a category")
async def update_category(
    category_id: UUID,
    payload: CategoryUpdate,
    session: SessionDep,
    _: AdminDep,
) -> CategoryRead:
    """Update selected category fields."""
    try:
        return CategoryRead.model_validate(
            await CatalogService(session).update_category(category_id, payload)
        )
    except CategoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Category not found"
        ) from None
    except ResourceConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Category slug already exists"
        ) from None


@router.delete(
    "/{category_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an unused category"
)
async def delete_category(category_id: UUID, session: SessionDep, _: AdminDep) -> Response:
    """Delete a category without products."""
    try:
        await CatalogService(session).delete_category(category_id)
    except CategoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Category not found"
        ) from None
    except CategoryInUseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Category is assigned to one or more products",
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
