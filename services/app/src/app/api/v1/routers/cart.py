from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import bearer_scheme, get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.cart import CartItemAdd, CartItemUpdate, CartRead
from app.services.cart import CartError, CartService

router = APIRouter(prefix="/cart", tags=["Cart"])
Session = Annotated[AsyncSession, Depends(get_db)]
Token = Annotated[str | None, Header(alias="X-Cart-Token", max_length=256)]


async def optional_user(
    session: Session,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    authorization: Annotated[str | None, Header()] = None,
) -> User | None:
    return await get_current_user(credentials, session) if authorization is not None else None


Owner = Annotated[User | None, Depends(optional_user)]


async def service(session: Session) -> AsyncIterator[CartService]:
    try:
        yield CartService(session)
    except CartError as exc:
        await session.rollback()
        raise HTTPException(exc.status, exc.detail) from None
    finally:
        if session.in_transaction():
            await session.rollback()


Service = Annotated[CartService, Depends(service)]


@router.post("", response_model=CartRead, response_model_exclude_none=True)
async def initialize(
    response: Response, service: Service, user: Owner, x_cart_token: Token = None
) -> CartRead:
    """Open or reuse a cart."""
    cart, token, created = await service.current(
        user.id if user else None, x_cart_token, create=True
    )
    if created:
        await service.save(cart)
    response.status_code = 201 if created else 200
    return await service.read(cart, token)


@router.get("", response_model=CartRead, response_model_exclude_none=True)
async def read(service: Service, user: Owner, x_cart_token: Token = None) -> CartRead:
    """Return cart items at current prices."""
    cart, _, _ = await service.current(user.id if user else None, x_cart_token)
    return await service.read(cart)


@router.post("/items", response_model=CartRead, response_model_exclude_none=True)
async def add(
    payload: CartItemAdd, service: Service, user: Owner, x_cart_token: Token = None
) -> CartRead:
    """Add a product or increase its quantity."""
    cart, _, _ = await service.current(user.id if user else None, x_cart_token)
    return await service.add(cart, payload.product_id, payload.quantity)


@router.patch("/items/{item_id}", response_model=CartRead, response_model_exclude_none=True)
async def change(
    item_id: UUID,
    payload: CartItemUpdate,
    service: Service,
    user: Owner,
    x_cart_token: Token = None,
) -> CartRead:
    """Set the quantity of a cart item."""
    cart, _, _ = await service.current(user.id if user else None, x_cart_token)
    return await service.change(cart, item_id, payload.quantity)


@router.delete("/items/{item_id}", status_code=204)
async def remove(item_id: UUID, service: Service, user: Owner, x_cart_token: Token = None) -> None:
    """Remove one cart item."""
    cart, _, _ = await service.current(user.id if user else None, x_cart_token)
    await service.change(cart, item_id, None)


@router.delete("", status_code=204)
async def clear(service: Service, user: Owner, x_cart_token: Token = None) -> None:
    """Remove all items from the cart."""
    cart, _, _ = await service.current(user.id if user else None, x_cart_token)
    await service.clear(cart)


@router.post("/merge", response_model=CartRead, response_model_exclude_none=True)
async def merge(
    service: Service, user: Annotated[User, Depends(get_current_user)], x_cart_token: Token = None
) -> CartRead:
    """Merge a guest cart into the current user’s cart."""
    return await service.merge(user.id, x_cart_token)
