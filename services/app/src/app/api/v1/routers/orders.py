from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.dependencies import get_current_user, require_roles
from app.api.v1.routers.cart import Owner, Session, Token
from app.models.order import OrderStatus
from app.models.user import User, UserRole
from app.schemas.orders import (
    AdminOrderPage,
    AdminOrderRead,
    OrderCreate,
    OrderListResponse,
    OrderRead,
    OrderStatusUpdate,
)
from app.services.cart import CartError
from app.services.order_promotions import DiscountError
from app.services.orders import OrderError, OrderService

router = APIRouter(prefix="/orders", tags=["Orders"])
UserDep = Annotated[User, Depends(get_current_user)]


async def service(session: Session) -> AsyncIterator[OrderService]:
    try:
        yield OrderService(session)
    except (CartError, OrderError, DiscountError) as exc:
        raise HTTPException(exc.status, exc.detail) from None
    finally:
        if session.in_transaction():
            await session.rollback()


Service = Annotated[OrderService, Depends(service)]


@router.post("", response_model=OrderRead, status_code=201)
async def checkout(
    payload: OrderCreate, service: Service, user: Owner, x_cart_token: Token = None
) -> OrderRead:
    """Place an order from the current cart."""
    return await service.checkout(user.id if user else None, x_cart_token, payload)


@router.get("", response_model=OrderListResponse)
async def history(
    service: Service,
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OrderListResponse:
    """List your orders, newest first."""
    return await service.list(user.id, page, page_size)


@router.get("/{order_id}", response_model=OrderRead)
async def detail(order_id: UUID, service: Service, user: UserDep) -> OrderRead:
    """Return one of your orders."""
    return await service.get(order_id, user.id)


admin_router = APIRouter(
    prefix="/admin/orders",
    tags=["Admin orders"],
    dependencies=[Depends(require_roles(UserRole.ADMIN))],
)


@admin_router.get("")
async def admin_orders(
    service: Service,
    status: OrderStatus | None = None,
    user_id: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AdminOrderPage:
    """Filter all orders, including guest orders."""
    return await service.admin_list(status, user_id, page, page_size)


@admin_router.get("/{order_id}")
async def admin_order(order_id: UUID, service: Service) -> AdminOrderRead:
    """Return order details and the discount snapshot."""
    return await service.admin_detail(order_id)


@admin_router.patch("/{order_id}/status")
async def change_status(
    order_id: UUID, payload: OrderStatusUpdate, service: Service
) -> AdminOrderRead:
    """Apply a permitted order status change."""
    return await service.change_status(order_id, payload.status)
