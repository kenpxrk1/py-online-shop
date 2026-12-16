from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_roles
from app.db.session import get_db
from app.models.user import UserRole
from app.schemas.promotions import (
    PromotionCreate,
    PromotionPage,
    PromotionPublicRead,
    PromotionRead,
    PromotionUpdate,
)
from app.services.promotions import PromotionError, PromotionService

router = APIRouter(tags=["Promotions"])
admin_only = [Depends(require_roles(UserRole.ADMIN))]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


async def service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncIterator[PromotionService]:
    try:
        yield PromotionService(session)
    except PromotionError as exc:
        await session.rollback()
        raise HTTPException(exc.status, exc.detail) from None


Service = Annotated[PromotionService, Depends(service)]


@router.get("/promotions")
async def public_list(
    service: Service, page: Page = 1, page_size: PageSize = 20
) -> PromotionPage[PromotionPublicRead]:
    """List current promotions with active products."""
    return await service.public_list(page, page_size)


@router.get("/promotions/{promotion_id}")
async def public_detail(promotion_id: UUID, service: Service) -> PromotionPublicRead:
    """Return a visible promotion and its active products."""
    return await service.public_detail(promotion_id)


@router.get("/admin/promotions", dependencies=admin_only)
async def admin_list(
    service: Service, page: Page = 1, page_size: PageSize = 20, is_active: bool | None = None
) -> PromotionPage[PromotionRead]:
    """List campaigns including inactive promotions."""
    return await service.admin_list(page, page_size, is_active)


@router.get("/admin/promotions/{promotion_id}", dependencies=admin_only)
async def admin_detail(promotion_id: UUID, service: Service) -> PromotionRead:
    """Return a promotion with all linked products."""
    return await service.admin_detail(promotion_id)


@router.post("/promotions", status_code=201, dependencies=admin_only)
async def create(payload: PromotionCreate, service: Service) -> PromotionRead:
    """Create a product promotion."""
    return await service.create(payload)


@router.patch("/promotions/{promotion_id}", dependencies=admin_only)
async def update(promotion_id: UUID, payload: PromotionUpdate, service: Service) -> PromotionRead:
    """Update a promotion or replace its product list."""
    return await service.update(promotion_id, payload)


@router.delete("/promotions/{promotion_id}", status_code=204, dependencies=admin_only)
async def deactivate(promotion_id: UUID, service: Service) -> None:
    """Deactivate a promotion without removing its links."""
    await service.deactivate(promotion_id)
