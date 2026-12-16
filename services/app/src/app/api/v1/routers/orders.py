from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.v1.dependencies import get_current_user
from app.api.v1.routers.cart import Owner, Session, Token
from app.models.user import User
from app.schemas.orders import OrderCreate, OrderListResponse, OrderRead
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
    return await service.checkout(user.id if user else None, x_cart_token, payload)


@router.get("", response_model=OrderListResponse)
async def history(
    service: Service,
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> OrderListResponse:
    return await service.list(user.id, page, page_size)


@router.get("/{order_id}", response_model=OrderRead)
async def detail(order_id: UUID, service: Service, user: UserDep) -> OrderRead:
    return await service.get(order_id, user.id)
