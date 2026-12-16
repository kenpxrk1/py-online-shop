from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user, require_roles
from app.db.session import get_db
from app.models.order_promotion import PromotionType
from app.models.user import User, UserRole
from app.schemas.order_promotions import (
    AssignmentResult,
    Assignments,
    MyPromotion,
    OrderPromotionCreate,
    OrderPromotionRead,
    OrderPromotionUpdate,
)
from app.schemas.promotions import PromotionPage
from app.services.order_promotions import DiscountError, OrderPromotionService

router = APIRouter(tags=["Order promotions"])
Admin = Annotated[User, Depends(require_roles(UserRole.ADMIN))]


async def service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AsyncIterator[OrderPromotionService]:
    try:
        yield OrderPromotionService(session)
    except DiscountError as exc:
        await session.rollback()
        raise HTTPException(exc.status, exc.detail) from None


Service = Annotated[OrderPromotionService, Depends(service)]


@router.post("/admin/order-promotions", status_code=201)
async def create(
    payload: OrderPromotionCreate, service: Service, admin: Admin
) -> OrderPromotionRead:
    """Create a public, personal or welcome discount."""
    return await service.create(payload)


@router.get("/admin/order-promotions")
async def list_promotions(
    service: Service,
    admin: Admin,
    kind: Annotated[PromotionType | None, Query(alias="type")] = None,
    is_active: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PromotionPage[OrderPromotionRead]:
    """Filter order discounts by type and activity."""
    return await service.list(kind, is_active, page, page_size)


@router.patch("/admin/order-promotions/{promotion_id}")
async def update(
    promotion_id: UUID, payload: OrderPromotionUpdate, service: Service, admin: Admin
) -> OrderPromotionRead:
    """Update a discount without changing its code or type."""
    return await service.update(promotion_id, payload)


@router.delete("/admin/order-promotions/{promotion_id}", status_code=204)
async def deactivate(promotion_id: UUID, service: Service, admin: Admin) -> None:
    """Deactivate an order discount."""
    await service.update(promotion_id, OrderPromotionUpdate(is_active=False))


@router.post("/admin/order-promotions/{promotion_id}/assignments")
async def assign(
    promotion_id: UUID, payload: Assignments, service: Service, admin: Admin
) -> AssignmentResult:
    """Assign a personal discount to active users."""
    return await service.assign(promotion_id, payload.user_ids, admin.id)


@router.delete("/admin/order-promotions/{promotion_id}/assignments/{user_id}", status_code=204)
async def revoke(promotion_id: UUID, user_id: UUID, service: Service, admin: Admin) -> None:
    """Revoke an unused discount."""
    await service.revoke(promotion_id, user_id)


@router.get("/me/order-promotions")
async def mine(
    service: Service, user: Annotated[User, Depends(get_current_user)]
) -> list[MyPromotion]:
    """List your personal and welcome discounts."""
    return await service.mine(user.id)
