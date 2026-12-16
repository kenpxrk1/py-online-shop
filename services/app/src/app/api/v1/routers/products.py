from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user, require_roles
from app.api.v1.routers.cart import Owner
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.catalog import (
    PaginatedProducts,
    ProductCreate,
    ProductListQuery,
    ProductRead,
    ProductSort,
    ProductUpdate,
    ProductViewPage,
)
from app.services.catalog import (
    CatalogService,
    CategoriesNotFoundError,
    ProductNotFoundError,
    ResourceConflictError,
)

router = APIRouter(tags=["Products"])
views_router = APIRouter(tags=["Products"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]
AdminDep = Annotated[User, Depends(require_roles(UserRole.ADMIN))]


def get_product_list_query(
    category_id: UUID | None = None,
    min_price: Annotated[Decimal | None, Query(ge=0, max_digits=12, decimal_places=2)] = None,
    max_price: Annotated[Decimal | None, Query(ge=0, max_digits=12, decimal_places=2)] = None,
    min_rating: Annotated[Decimal | None, Query(ge=1, le=5, max_digits=3, decimal_places=2)] = None,
    sort: ProductSort = ProductSort.CREATED_DESC,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProductListQuery:
    try:
        return ProductListQuery(
            category_id=category_id,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            sort=sort,
            page=page,
            page_size=page_size,
        )
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from None


@router.get("", response_model=PaginatedProducts, summary="List active products")
async def list_products(
    query: Annotated[ProductListQuery, Depends(get_product_list_query)],
    session: SessionDep,
) -> PaginatedProducts:
    """Filter and sort active products."""
    return await CatalogService(session).list_products(query)


@router.get("/{product_id}", response_model=ProductRead, summary="Get an active product")
async def get_product(product_id: UUID, session: SessionDep, user: Owner) -> ProductRead:
    """Return an active product and record signed-in views."""
    try:
        return await CatalogService(session).get_product(product_id, user.id if user else None)
    except ProductNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product not found"
        ) from None


@router.post(
    "",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a product",
)
async def create_product(payload: ProductCreate, session: SessionDep, _: AdminDep) -> ProductRead:
    """Create a product with optional categories."""
    try:
        return await CatalogService(session).create_product(payload)
    except CategoriesNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="One or more categories not found"
        ) from None
    except ResourceConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Product slug already exists"
        ) from None


@router.patch("/{product_id}", response_model=ProductRead, summary="Update a product")
async def update_product(
    product_id: UUID,
    payload: ProductUpdate,
    session: SessionDep,
    _: AdminDep,
) -> ProductRead:
    """Update selected product fields."""
    try:
        return await CatalogService(session).update_product(product_id, payload)
    except ProductNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product not found"
        ) from None
    except CategoriesNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="One or more categories not found"
        ) from None
    except ResourceConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Product slug already exists"
        ) from None


@router.delete(
    "/{product_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Deactivate a product"
)
async def deactivate_product(product_id: UUID, session: SessionDep, _: AdminDep) -> Response:
    """Hide the product from the catalog."""
    try:
        await CatalogService(session).deactivate_product(product_id)
    except ProductNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Product not found"
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@views_router.get("/me/product-views")
async def history(
    session: SessionDep,
    user: Annotated[User, Depends(get_current_user)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProductViewPage:
    """List recently viewed active products."""
    return await CatalogService(session).history(user.id, page, page_size)
