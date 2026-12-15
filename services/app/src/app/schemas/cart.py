from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.cart import CartStatus

Quantity = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class CartItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Quantity


class CartItemAdd(CartItemUpdate):
    product_id: UUID


class CartProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    slug: str
    image_url: str | None


class CartItemRead(BaseModel):
    id: UUID
    product: CartProductRead
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    is_available: bool


class CartRead(BaseModel):
    id: UUID
    status: CartStatus
    items: list[CartItemRead]
    items_count: int
    subtotal: Decimal
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None
    guest_token: str | None = None
